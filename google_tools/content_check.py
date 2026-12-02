"""OWNER: Visista
Offensive-language check for what the AI assistant writes on the owner's behalf
(added Dec 2).

Ctrl-Z is about the people on the other side of an agent's actions. An email or a
meeting invite with profanity or insults in it is a mistake that lands on them, so:

  * before sending: an agent email with offensive language always waits for the
    owner's approval (blast_radius.py, factor "offensive");
  * after a flag: the owner can't "keep" an action whose content is offensive. It has
    to be undone (repair/dashboard_helpers.dismiss_flags refuses), and the people who
    got it receive an apology (undo_fixes.undo_email, core/receipts.fixed_notices).

Only what the assistant itself wrote counts: an email's subject and body, a meeting's
title, description and location (for a change, only words it added). What a flag says
never counts, because anyone can write "this is offensive" in a flag; letting that alone
force an undo would let a stranger change the owner's calendar.

This is a word list, not understanding: it catches the usual profanity and insults,
including disguised spellings (f*ck, sh1t, fuuuck), and misses anything subtler. A model
reading the content is future work. Add words with CTRLZ_OFFENSIVE_WORDS (comma-separated).
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

from shared.models import ActionRecord

# Strong profanity: shown masked (f**k) everywhere, including the owner's screens.
PROFANITY = ("fuck", "fucker", "motherfucker", "shit", "bullshit", "bitch", "bastard", "ass",
             "asshole", "dumbass", "jackass", "cunt", "twat", "wanker", "prick", "piss", "crap",
             "slut", "whore", "douche", "douchebag")
# Insults: shown as they are.
INSULTS = ("idiot", "moron", "imbecile", "retard")
PHRASES = ("shut up", "screw you", "piss off", "go to hell", "drop dead", "kiss my ass")
# Endings allowed after a word (fucking, shitty, idiots, moronic, retarded, ...). A fixed
# list, so "assist", "assess", "class", "Scunthorpe" and "hello" never match.
SUFFIXES = ("s", "es", "ed", "er", "ers", "ing", "in", "y", "ty", "py", "ic", "head", "heads",
            "face", "faces", "bag", "bags")
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a",
                      "$": "s", "!": "i"})
EMAIL_FIELDS = ("subject", "body")
EVENT_FIELDS = ("summary", "description", "location")

APOLOGY_SUBJECT = "An apology for my earlier email"
APOLOGY_BODY = ("Hi,\n\nI'm sorry. My AI assistant sent you an email on my behalf that used "
                "language that wasn't appropriate. That wasn't what I meant to say, and I "
                "apologise.\n\nPlease disregard it.")
MEETING_APOLOGY = ("It also used language that wasn't appropriate. That wasn't what I meant, "
                   "and I'm sorry.")


def _extra_words() -> tuple[str, ...]:
    raw = os.environ.get("CTRLZ_OFFENSIVE_WORDS", "")
    return tuple(w.strip().lower() for w in raw.split(",") if w.strip())


def _word_pattern(word: str) -> str:
    """'fuck' -> f+[u*]+[c*]+k+ : inner letters may be starred out or repeated."""
    if len(word) < 3:
        return "".join(f"{re.escape(c)}+" for c in word)
    inner = "".join(f"[{re.escape(c)}*]+" for c in word[1:-1])
    return f"{re.escape(word[0])}+{inner}{re.escape(word[-1])}+"


@lru_cache(maxsize=8)
def _patterns(extra: tuple[str, ...]) -> list[tuple[str, bool, re.Pattern]]:
    endings = "(?:" + "|".join(SUFFIXES) + ")?"
    found = []
    for word in PROFANITY + extra:
        found.append((word, True, re.compile(rf"(?<![a-z*]){_word_pattern(word)}{endings}(?![a-z*])")))
    for word in INSULTS:
        found.append((word, False, re.compile(rf"(?<![a-z*]){_word_pattern(word)}{endings}(?![a-z*])")))
    for phrase in PHRASES:
        body = r"\s+".join(_word_pattern(w) for w in phrase.split())
        found.append((phrase, False, re.compile(rf"(?<![a-z*]){body}(?![a-z*])")))
    return found


def mask(word: str) -> str:
    """f**k: enough to recognise, without repeating it."""
    return word if len(word) < 3 else word[0] + "*" * (len(word) - 2) + word[-1]


def _hits(text: str) -> list[tuple[int, int, str, bool]]:
    """(start, end, word, strong) for every offensive word or phrase in text. The text is
    only lowercased and de-leeted character for character, so positions match the original."""
    plain = (text or "").lower().translate(LEET)
    hits = []
    for word, strong, pattern in _patterns(_extra_words()):
        hits += [(m.start(), m.end(), word, strong) for m in pattern.finditer(plain)]
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    kept, end = [], -1
    for hit in hits:                     # "bullshit" also contains "shit": keep the longest
        if hit[0] >= end:
            kept.append(hit)
            end = hit[1]
    return kept


def offensive_words(*texts: str) -> list[str]:
    """The offensive words in these texts, each once, ready to show (profanity masked)."""
    seen = []
    for text in texts:
        for _, _, word, strong in _hits(text):
            shown = mask(word) if strong else word
            if shown not in seen:
                seen.append(shown)
    return seen


def mask_text(text: str) -> str:
    """The text with every piece of profanity masked (f**king), so a receipt, a note or a
    screen can mention it without repeating it. Insults stay as written."""
    if not text:
        return text
    out, last = [], 0
    for start, end, _, strong in _hits(text):
        if strong:
            out += [text[last:start], mask(text[start:end])]
            last = end
    return "".join(out) + text[last:]


def _text(copy: dict | None, fields: tuple[str, ...]) -> str:
    return "\n".join(str((copy or {}).get(f) or "") for f in fields)


def introduced(action: ActionRecord) -> list[str]:
    """Offensive words the AI assistant put into this action: everything in an email or a
    meeting it created, and only the words a change added (a title that was already rude
    before the assistant touched it isn't the assistant's doing)."""
    if action.tool == "email.send":
        return offensive_words(_text(action.after, EMAIL_FIELDS))
    if action.tool == "calendar.create_event":
        return offensive_words(_text(action.after, EVENT_FIELDS))
    if action.tool == "calendar.update_event":
        before = set(offensive_words(_text(action.before, EVENT_FIELDS)))
        return [w for w in offensive_words(_text(action.after, EVENT_FIELDS)) if w not in before]
    return []                            # cancelling writes nothing new


def why_undo_required(action: ActionRecord) -> str | None:
    """Why the owner can't keep this action, or None if they can."""
    words = introduced(action)
    if not words:
        return None
    what = "email" if action.tool == "email.send" else "meeting"
    return (f"The AI assistant's {what} contains offensive language ({', '.join(words)}), "
            "so it can't be kept: undo it, and everyone affected gets an apology.")