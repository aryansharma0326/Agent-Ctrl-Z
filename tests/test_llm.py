"""OWNER: Varuni. Tests for core/llm.py (no real network calls)."""
import io
import json

from core import llm


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def reply_with(content):
    body = {"choices": [{"message": {"content": content}}]}
    return lambda request, timeout: FakeResponse(json.dumps(body).encode())


def test_no_key_means_no_call(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    called = []
    monkeypatch.setattr(llm.urllib.request, "urlopen", lambda *a, **k: called.append(1))
    assert llm.available() is False
    assert llm.ask_json("system", "user") is None
    assert called == []


def test_returns_the_json_object(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    seen = {}

    def fake(request, timeout):
        seen["body"] = json.loads(request.data)
        seen["auth"] = request.get_header("Authorization")
        return reply_with('{"label": "conflict"}')(request, timeout)

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake)
    assert llm.ask_json("system", "user") == {"label": "conflict"}
    assert seen["auth"] == "Bearer test-key"
    assert seen["body"]["temperature"] == 0
    assert seen["body"]["response_format"] == {"type": "json_object"}


def test_bad_replies_and_errors_return_none(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    for content in ("not json", '["a list"]', '"a string"'):
        monkeypatch.setattr(llm.urllib.request, "urlopen", reply_with(content))
        assert llm.ask_json("s", "u") is None

    def boom(request, timeout):
        raise TimeoutError("slow")
    monkeypatch.setattr(llm.urllib.request, "urlopen", boom)
    assert llm.ask_json("s", "u") is None


def test_model_can_be_changed(monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    assert llm.model_name() == llm.DEFAULT_MODEL
    monkeypatch.setenv("LLM_MODEL", "qwen/qwen3-32b")
    assert llm.model_name() == "qwen/qwen3-32b"


def http_error(code, retry_after=None):
    import urllib.error
    headers = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError(llm.URL, code, "error", headers, None)


def test_rate_limits_are_retried_until_an_answer_comes(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    waits, calls = [], []
    monkeypatch.setattr(llm.time, "sleep", waits.append)

    def flaky(request, timeout):
        calls.append(1)
        if len(calls) < 3:
            raise http_error(429, "1.5" if len(calls) == 1 else None)
        return reply_with('{"label": "fine"}')(request, timeout)
    monkeypatch.setattr(llm.urllib.request, "urlopen", flaky)
    assert llm.ask_json("s", "u") == {"label": "fine"}
    assert waits == [1.5, 4.0]          # Retry-After first, then backoff (2 * 2**1)


def test_retries_give_up_and_other_errors_are_not_retried(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    calls = []

    def always(code):
        def fail(request, timeout):
            calls.append(code)
            raise http_error(code)
        return fail
    monkeypatch.setattr(llm.urllib.request, "urlopen", always(429))
    assert llm.ask_json("s", "u") is None and len(calls) == llm.RETRIES + 1
    calls.clear()
    monkeypatch.setattr(llm.urllib.request, "urlopen", always(401))   # bad key: no retry
    assert llm.ask_json("s", "u") is None and calls == [401]


def test_waits_are_capped(monkeypatch):
    assert llm._wait(http_error(429, "999"), 0) == llm.MAX_WAIT_SECONDS
    assert llm._wait(http_error(503), 10) == llm.MAX_WAIT_SECONDS
