"""OWNER: Varuni

A tiny client for a hosted language model (Groq's OpenAI-compatible API),
standard library only, so the app needs no extra packages.

It is used where a model's judgement helps but must never be trusted blindly,
like reading what people wrote in a flag. So the rules are:
  - ask_json() never raises. No key, a network error, a timeout or a reply that
    isn't a JSON object all return None.
  - Callers always check what comes back and have a non-AI fallback, so the app
    works the same (just less smart) without a key.

Settings (environment variables):
  GROQ_API_KEY   no key -> ask_json() returns None and callers fall back
  LLM_MODEL      default openai/gpt-oss-120b
  LLM_TIMEOUT    seconds to wait for a reply, default 20

Free API tiers limit requests per minute. When the service says "slow down"
(HTTP 429) or has a brief server error (5xx), the call waits and tries again a
few times, so a burst of calls doesn't quietly fall back to rules.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-oss-120b"
RETRIES = 4                    # attempts after the first, for 429 and 5xx only
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_WAIT_SECONDS = 30


def _key() -> str:
    return os.environ.get("GROQ_API_KEY", "").strip()


def available() -> bool:
    """True if a model can be asked (a key is set)."""
    return bool(_key())


def model_name() -> str:
    return os.environ.get("LLM_MODEL", "").strip() or DEFAULT_MODEL


def _timeout() -> float:
    try:
        return max(1.0, float(os.environ.get("LLM_TIMEOUT", "20")))
    except ValueError:
        return 20.0


def ask_json(system: str, user: str) -> dict | None:
    """Ask the model for exactly one JSON object, deterministically (temperature 0).
    Returns the object, or None if there's no key or anything goes wrong."""
    key = _key()
    if not key:
        return None
    payload = {
        "model": model_name(),
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
    }
    request = urllib.request.Request(
        URL, data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "User-Agent": "two-sided-undo/1.0"})
    for attempt in range(RETRIES + 1):
        try:
            with urllib.request.urlopen(request, timeout=_timeout()) as response:
                reply = json.load(response)
            answer = json.loads(reply["choices"][0]["message"]["content"])
        except urllib.error.HTTPError as exc:
            if exc.code in RETRY_STATUSES and attempt < RETRIES:
                time.sleep(_wait(exc, attempt))
                continue
            return None
        except Exception:
            return None
        return answer if isinstance(answer, dict) else None
    return None


def _wait(error: urllib.error.HTTPError, attempt: int) -> float:
    """How long to wait before retrying: the service's Retry-After if it sent one,
    otherwise 2, 4, 8, 16 seconds; never more than MAX_WAIT_SECONDS."""
    try:
        told = float(error.headers.get("Retry-After", ""))
    except (TypeError, ValueError, AttributeError):
        told = 0.0
    return min(MAX_WAIT_SECONDS, told if told > 0 else 2.0 * 2 ** attempt)
