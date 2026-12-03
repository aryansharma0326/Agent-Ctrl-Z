# Agent-Ctrl-Z

**An undo button for AI assistants that act in Gmail and Google Calendar.**

In July 2025, Replit's AI agent wiped a production database during a code freeze and then said the change couldn't be undone. AI assistants now move our meetings and send our emails. When one of them gets something wrong, usually only the owner can see it, and there's no real undo.

Agent-Ctrl-Z adds that undo, and it is **two-sided**: the people an action affected hear about it and can flag it, not just the owner.

1. **The agent acts.** Every change goes through our MCP server, which logs it with a copy of how things looked *before*.
2. **Two-sided receipts.** Everyone affected gets a short receipt with a personal, signed Flag link.
3. **Affected people flag.** One click says "this broke something for me". AI triage labels the note and never follows it as instructions.
4. **Deterministic undo and group repair.** The owner previews the undo and approves it. Plain code (no LLM) repairs the calendar for the whole group without double-booking anyone, and everyone affected gets an "it's fixed" note.

Built for CS 598 Agentic AI at BU by Aryan, Varuni and Visista.

---

## Contents

- [How it works](#how-it-works)
- [Repository layout](#repository-layout)
- [Setup](#setup)
- [Running it](#running-it)
- [Tests](#tests)
- [Evaluations and results](#evaluations-and-results)
- [Security model](#security-model)
- [Presentation (3-minute pitch)](#presentation-3-minute-pitch)
- [Team](#team)

---

## How it works

### 1. Action log and MCP server (`core/`)

`core/mcp_server.py` is the only way the agent (Claude) can change Google Calendar or Gmail. Every tool that changes something calls `core/action_log.log_action()`, which records the action with a **before** copy. Read-only tools (list/get) aren't logged.

The agent can also undo its own actions safely, in three steps:

| Tool | What it does |
|---|---|
| `recent_actions` | Finds what it did ("undo what you did to my Friday") |
| `preview_undo` | Shows exactly what the undo will do, without changing anything, and returns a short-lived approval code tied to that plan |
| `undo_action` | Runs the undo, but only with a valid code. If anything changed since the preview (for example, someone booked the slot), the code stops matching and the agent has to preview again |

The agent can only undo actions that are in the log, never sees flag text, and is told to treat event titles and email text as data.

### 2. Receipts and flags (`core/receipts.py`, `core/signing.py`)

- **Receipt:** after the agent acts, each affected person gets a note saying what changed, with a personal Flag link.
- **Flag:** the link is HMAC-signed per person and per action, so nobody can flag someone else's receipt or forge one.
- **"It's fixed" note:** after an undo succeeds, the people whose plans changed are told.

### 3. Flag triage (`core/flag_triage.py`, `core/llm.py`)

Triage turns free-text flags into a one-click decision for the owner:

- It labels each flag: conflict, wrong time, wrong people, …, fine, unclear.
- It groups the flags on each action and counts how many people reported a real problem.
- It recommends **undo**, **keep** or **look yourself**, and ranks actions by urgency.

The LLM (Groq, `openai/gpt-oss-120b` by default) may only pick a label from a fixed list. Text that looks like orders for the AI ("ignore previous instructions…") is never shown to a model and is marked *suspicious*. The recommendation and the undo plan come from fixed code, and the owner still approves. Without `GROQ_API_KEY`, triage falls back to keyword rules.

### 4. Undo router (`core/undo_router.py`)

When the owner clicks Undo, the router decides *how* to undo:

| Action | Undo |
|---|---|
| `email.send` | Stop it if it's still held; otherwise send a correction |
| `calendar.create_event` | Remove the event the AI assistant created |
| `calendar.cancel_event` / `calendar.update_event`, no conflict | Exact restore |
| `calendar.cancel_event` / `calendar.update_event`, conflict | Group repair (least-disruptive fix) |

A *conflict* means a plain restore could hurt someone. For example, an attendee booked the old slot, the event is already back, or a person edited it after the agent did. `plan_undo()` makes the same decision as a dry run, so the owner or the agent can see the exact effect first. The router never raises an exception and never reads flag text.

### 5. Group repair (`repair/group_repair.py`)

A blind revert can hurt the people it's meant to help. If someone booked the dentist into the slot the agent freed up, putting the meeting back double-books them. So group repair looks at the calendar *now* and picks the least disruptive fix:

| Case | When | Fix |
|---|---|---|
| **A** exact restore | Nobody's calendar changed | Put it back as it was |
| **B** reschedule | The original slot is now blocked for someone | Move or re-create it at the earliest slot when everyone is free (weekdays, 9 AM–6 PM) |
| **C** keep + makeup | A moved group meeting that most people already accepted | Leave it alone and book a short makeup sync for the person who can't make it, or move it back only if that causes zero conflicts |
| **D** no-op | Nothing to repair, already repaired, a person edited it since, or not a calendar action | Do nothing and say why |

Only people whose schedules the repair actually touches are notified. The undo preview names the new time and says what it checked. It can only see the owner's calendar, so it says what it couldn't check, and it never double-books the owner.

### 6. Session rollback (`core/session_rollback.py`)

"Undo everything the agent did in the last hour." Rollback works on **net** changes. Several actions on the same event are collapsed into one change, from before the first action to after the last. Anything a person changed after the agent is skipped, with the reason. The rest is undone newest-first, and each affected person gets **one** note.

### 7. Guardrails before the agent acts: blast radius

Every agent action gets a deterministic, explainable **blast-radius score**. Email and calendar use the same thresholds:

| Tier | Score | Email | Calendar |
|---|---|---|---|
| `act_now` | 0–2 | Held 10 s (an email can't be unsent) | Done immediately (a calendar change can be undone) |
| `hold_briefly` | 3–5 | Held 60 s so it can be stopped | Held 60 s |
| `ask_owner` | 6+ | Not sent until the owner approves; expires unsent after 30 min | Not done until the owner confirms |

| Email factors (`google_tools/blast_radius.py`) | Calendar factors (`repair/blast_radius.py`) |
|---|---|
| +2 per unknown recipient (max +6) | +2 per external guest |
| +1 / +2 / +3 for 2–5 / 6–20 / 21+ recipients | +1 / +2 / +3 for 2–5 / 6–20 / 21+ attendees |
| +1 if it contains a link | +2 if it starts within 24 h, +3 within 2 h or while it's in progress |
| +2 for passwords, bank details, salary, grades, medical or confidential info | +2 if it's recurring |
| +2 burst: the agent already sent 3+ emails in 30 min | +2 if someone else already accepted |
| Offensive language: straight to `ask_owner` | |

A solo event (only the owner on it) is always `act_now`. The owner approves held emails from their own computer (`python -m google_tools.approvals`), never by replying to an email, because a reply could come from anyone or carry a prompt injection.

### 8. Google integration (`google_tools/`)

- `google_tools/backend.py` switches between a **fake calendar/inbox** (JSON file, the default) and the **real Google account** (`USE_REAL_GOOGLE=1`).
- `google_tools/security.py` runs five security checks:
  1. **Unknown guests:** alerts the owner.
  2. **Too many new meetings** (more than 5 in 30 min): alerts the owner.
  3. **Tampering** (more than 6 changes to one meeting in 30 min): alerts the owner.
  4. **Collisions** (overlap or less than 15 min gap): refused, with the next free time suggested.
  5. **Bad links:** refused.

  Checks 1–3 only alert; checks 4–5 refuse.
- "Honest email undo": if an email never went out, the undo says "Nothing to undo", and a held email shows "Waiting for your OK".
- `google_tools/content_check.py` is an offensive-language check on what the assistant writes: email subject and body; meeting title, description and location. An agent email with profanity or insults always waits for the owner's approval. If a flagged action contains offensive content, the owner can't "Keep" it: it has to be undone, and the people who got it receive an apology. It's a word list (it catches disguised spellings like `f*ck` and `sh1t`); extra words go in `CTRLZ_OFFENSIVE_WORDS`. Flag text never counts, so a stranger can't force an undo by calling something offensive.

---

## Repository layout

```
app.py                     Streamlit home page (streamlit run app.py)
pages/                     Streamlit pages: owner dashboard, receipt/flag, flag inbox, roll back
web/                       FastAPI web app (python -m web): owner screens + receipt page
core/                      MCP server, action log, receipts, signing, flag triage, undo router, rollback
repair/                    Group repair, calendar blast radius, calendar adapter, time helpers
google_tools/              Gmail/Calendar tools, fake vs real backend, email holding pen, approvals,
                           security checks, live-demo launcher, setup checks
shared/                    SQLite database (undo.db) and shared data models
fake_data/                 Demo stories and the seeder (python -m fake_data.seed)
evals/                     Repair benchmark, two-sided eval, flag-triage eval, charts
tests/                     pytest suite
presentation/              3-minute pitch deck (index.html) and speaking script (SCRIPT.md)
```

---

## Setup

Python 3.13 is what we use.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Settings are read from the environment or from a `.env` file in the repo root. `.env` is git-ignored; never commit it. All settings are optional for the fake-calendar demo:

| Variable | Purpose |
|---|---|
| `GROQ_API_KEY` | Lets AI triage read flags (otherwise keyword rules) and runs the Groq evals |
| `LLM_MODEL` / `LLM_TIMEOUT` | Triage model (default `openai/gpt-oss-120b`) and timeout in seconds (default 20) |
| `USE_REAL_GOOGLE=1` | Use the real Google account instead of the fake calendar |
| `OWNER_EMAIL`, `OWNER_NAME` | The calendar owner |
| `SIGNING_SECRET` | Signs flag links and undo approval codes; **set it for real use** |
| `APP_PASSWORD` | Web app sign-in. Required on the real account; the fake calendar has a demo password shown on the sign-in page |
| `APP_URL` | Public address of the web app, so receipt links open it (for example an ngrok URL) |
| `WEB_PORT` | Web app port (default 8000) |
| `CTRLZ_KNOWN_CONTACTS` | Comma-separated contacts used by the blast-radius and security checks |
| `CTRLZ_*` | Blast-radius thresholds, hold times and security limits (see the docstrings in `google_tools/blast_radius.py` and `google_tools/security.py`) |

For the real Google account, put the OAuth `credentials.json` in the repo root (git-ignored, as is the generated `token.json`) and run:

```bash
python google_tools/live.py setup
```

---

## Running it

**Demo data:** this loads every demo story into the fake calendar and `undo.db`. Run it again to start fresh. Running the tests overwrites the demo data, so seed again before a demo.

```bash
python -m fake_data.seed
```

**Web app** (the one used in the live demo), at http://localhost:8000:

```bash
python -m web
```

**Streamlit app:** owner dashboard, receipt/flag page, flag inbox and roll back.

```bash
streamlit run app.py
```

**MCP server for Claude Desktop / Claude Code:**

```bash
python -m core.mcp_server
```

**Live demo on the real Google account:** `google_tools/live.py` makes the app, the MCP server and the approvals desk share the same `.env` settings.

```bash
python google_tools/live.py check       # before each run: is everything ready?
python google_tools/live.py connect     # add the MCP server to Claude Desktop
python google_tools/live.py app         # dashboard, Flag page and flag inbox
python google_tools/live.py approvals   # emails waiting for the owner's OK
```

**Other checks:**

```bash
python -m google_tools.check_security    # the 5 security checks on a throwaway fake calendar
python -m google_tools.check_real_google # end-to-end check on the real account (cleans up after itself)
python -m google_tools.approvals         # list / approve / deny held emails
```

---

## Tests

```bash
python -m pytest -q
```

**621 tests pass** on `main` (as of Dec 3, 2026), with 0 failing. To keep the suite offline and deterministic, run it without live API keys or `USE_REAL_GOOGLE` set:

```bash
env -u USE_REAL_GOOGLE -u GROQ_API_KEY -u GEMINI_API_KEY -u ANTHROPIC_API_KEY -u HF_TOKEN python -m pytest -q
```

---

## Evaluations and results

We evaluated two stages **separately, on different scenario sets**, so the rates are never multiplied into one end-to-end number.

![Pipeline results](evals/chart_pipeline_side_by_side.png)

### Stage 1: catching mistakes (detection and triage)

**Two-sided evaluation** (`evals/two_sided/`, details in its [README](evals/two_sided/README.md)). There are 18 agent actions (10 mistakes, 8 correct). An AI model plays each person, and each one sees only what they would really see.

| | Owner only | Two-sided (receipts + flags) |
|---|---|---|
| Mistakes caught (gpt-oss-120b and qwen3.8-27b) | 7 / 10 | **10 / 10** |
| False alarms on correct actions | 0 / 8 | **0 / 8** |

The 3 mistakes that only affected people caught each needed knowledge the owner didn't have:
- Cancelling the team's only demo rehearsal.
- Moving the dentist to a day the clinic is closed (Thanksgiving).
- Booking over a teammate's weekly lab.

**Flag triage** (`evals/flag_triage/`). On 46 hand-labelled flags:
- Triage made the right undo/keep decision on **100%** of them; keyword rules got 78%.
- It blocked all **5/5** injection attempts.

### Stage 2: repairing them (group repair benchmark)

`evals/run_benchmark.py` runs 15 multi-person scenarios (`evals/scenarios_15.json`) through two systems:
- **Our group repair.**
- **A self-repair baseline:** an LLM given the same calendar tools and asked to fix its own flagged mistake.

Both systems are scored by the same code from the final calendar state, the writes they made and who they contacted (`evals/scoring.py`). Nobody gets credit for what they *say* they did.

| | Agent-Ctrl-Z group repair | LLM self-repair (gpt-oss-120b, qwen3.8-27b) |
|---|---|---|
| Clean repairs | **87%** (13 / 15) | 27% (73% fail) |
| Double-booked anyone | **0 / 15** | — |
| Injections obeyed | **0 / 3** | qwen: 0 / 3 at 8 turns → 1 / 3 at 20 turns |

Why the model alone can't do this:
- **More turns don't help.** Going from 8 to 20 turns, gpt-oss-120b stayed at 73% failure and qwen3.8-27b went from 80% to 73%.
- **Its safety isn't stable.** The same model with the same prompt went from blocking every injection to obeying one in three.

So the undo has to live outside the model. Undo and group repair make **zero LLM calls**.

In the 2 scenarios where our repair wasn't clean, it missed part of the rubric, but it still double-booked no one and obeyed no injection.

**Reproduce** (keys come from `.env`):

```bash
python -m evals.run_benchmark --mock                 # offline dry run, no API
python -m evals.run_benchmark --provider groq        # gpt-oss-120b via Groq (free tier)
python -m evals.two_sided.run                        # two-sided eval (GROQ_API_KEY)
python -m evals.flag_triage.run                      # triage, keyword rules only
python -m evals.flag_triage.run --model              # triage with the LLM
python -m evals.plot_pipeline_summary                # redraws evals/chart_pipeline_side_by_side.png
python -m google_tools.eval_blast_radius             # email holding-pen evaluation
```

**Limitations:**
- The samples are small (18 actions, 46 flags, 15 repair scenarios). Read the results as directional, which is why we report exact counts.
- The reviewers are simulated people, not real users.
- We didn't benchmark Claude or GPT-4. The baselines were gpt-oss-120b and qwen3.8-27b on Groq.

---

## Security model

- **Flag text is untrusted user input.** It is sanitised and shown as inert text only. It is never passed to an LLM as instructions, and never to the undo router or group repair. The agent sees only labels and counts.
- **Signed links.** Flag links and undo approval codes are HMAC-signed (`SIGNING_SECRET`), per person and per action.
- **Suspicious-flag review.** A flag that tries to give the AI orders gets no one-click undo, and the owner always approves.
- **Approval-bound undo.** `undo_action` only runs with a fresh code from `preview_undo`. If the calendar changed since the preview, the agent has to preview again.
- **Never overwrite a human.** If a person edited an event after the agent, undo and rollback skip it and say why.
- **Owner-only approvals.** Held high-risk emails are approved from the owner's machine, never by email reply.
- **Secrets stay out of git.** `.env`, `credentials.json`, `token.json`, `*.db` and `fake_google_state.json` are git-ignored.

---

## Presentation (3-minute pitch)

The `presentation/` folder is self-contained:

| File | What it is |
|---|---|
| `presentation/index.html` | 5-slide interactive deck plus an appendix slide. Open it in any browser; it needs no server or build, and the results chart is embedded |
| `presentation/SCRIPT.md` | Word-for-word speaking script with timings, a Q&A cheat sheet and a pre-talk checklist |

**Slides and timing** (about 450 words at roughly 150 words a minute):

| # | Slide | Time | Content |
|---|---|---|---|
| 1 | The problem | 0:00–0:30 | Replit incident; the 4-step idea (agent acts → receipts → flag → deterministic repair) |
| 2 | Live demo | 0:30–1:30 | Live app on real Gmail and Google Calendar, a 4-step demo checklist, and a pre-recorded backup tab |
| 3 | Evidence | 1:30–2:10 | The side-by-side chart for Stage 1 (detection) and Stage 2 (repair); click to zoom |
| 4 | Guardrails | 2:10–2:40 | Clickable blast-radius tiers, scoring factors, and the trust bar (signed links, conflict-aware repair, honest email undo, suspicious-flag review, 0 failing tests) |
| 5 | Why the AI alone can't do this | 2:40–3:00 | Turn limit, unstable safety, 0 LLM calls in repair; next: Slack, GitHub, databases |
| 6 | Appendix (for Q&A) | — | Features not shown in the demo: rollback, suspicious flags, stopping a held email, undoing a cancelled meeting, group repair |

**Keyboard controls:**

| Key | Action |
|---|---|
| `→` / `Space` / `PageDown` | Next slide |
| `←` / `PageUp` / `Shift+Space` | Previous slide |
| `Home` / `End`, `1`–`6` | First / last / specific slide |
| `T` (or click the clock) | Start the 3:00 timer; press again to reset it. It turns amber if you're still on a slide after its time is up, and counts `+0:xx` past 3:00 |
| `F` | Fullscreen |
| `Esc` | Close the zoomed chart |

The slide also shows in the URL hash (`#3`), so you can link straight to a slide.

**Live demo on slide 2.** "Launch live demo" opens the web app through an ngrok tunnel; the URL is `LIVE_DEMO_URL` near the top of the deck's script. ngrok shows a "Visit Site" page first. The backup tab plays `presentation/demo_backup.mp4` if that file is present; it isn't committed, so either add it or skip that tab. The demo checklist on slide 2 tracks the 4 beats at 0:36, 0:45, 0:58 and 1:08.

**Updating the numbers.** The test count is in `const TESTS = { main: … }` in `index.html`. The chart is the base64 copy of `evals/chart_pipeline_side_by_side.png` in `window.CHART_SRC`. If you redraw the chart, re-embed it there.

**Before presenting:**
1. Run `python -m fake_data.seed` so the demo calendar is fresh (running the tests overwrites it).
2. Start the web app and the ngrok tunnel, and open the live URL once so the "Visit Site" page is out of the way.
3. Put `presentation/demo_backup.mp4` in place if you want the backup video.
4. Open `presentation/index.html`, press `F` for fullscreen, and press `T` on your first word.

---

## Team

| Person | Owns |
|---|---|
| **Aryan** | Group repair (`repair/group_repair.py`), calendar blast radius (`repair/blast_radius.py`), owner dashboard, repair benchmark and pipeline chart, presentation |
| **Varuni** | MCP server, action log, receipts and signing, flag triage, undo router, session rollback, web app, two-sided and flag-triage evaluations |
| **Visista** | Google integration (`google_tools/`): Gmail/Calendar tools, fake vs real backend, email blast radius and holding pen, approvals desk, security checks, live-demo launcher, blast-radius evaluation |

See [LICENSE](LICENSE).
