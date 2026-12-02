"""Tests for google_tools/live.py, the live-demo launcher. Nothing here touches Google."""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

from google_tools import live

KEYS = ("USE_REAL_GOOGLE", "OWNER_EMAIL", "CTRLZ_OWNER_EMAIL", "CTRLZ_KNOWN_CONTACTS",
        "SIGNING_SECRET", "CTRLZ_ALLOW_LOCAL_LINKS", "APP_URL", "CTRLZ_GOOGLE_LOGIN",
        "GROQ_API_KEY")


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A pretend repo folder; every setting live.py may write is put back afterwards."""
    for key in KEYS:
        monkeypatch.setenv(key, "x")     # registers the key so monkeypatch restores it
        monkeypatch.delenv(key)
    monkeypatch.setattr(live, "ROOT", tmp_path)
    monkeypatch.setattr(live, "ENV_FILE", tmp_path / ".env")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def answers(*replies):
    replies = list(replies)
    return lambda question: replies.pop(0)


def test_update_env_keeps_other_lines(home):
    env = home / ".env"
    env.write_text('# my keys\nGROQ_API_KEY=abc\nexport APP_URL="https://old.example.org"\n')
    live.update_env({"APP_URL": None, "OWNER_EMAIL": "you@gmail.com"})
    text = env.read_text()
    assert "# my keys" in text and "GROQ_API_KEY=abc" in text
    assert "APP_URL" not in text
    assert live.read_env() == {"GROQ_API_KEY": "abc", "OWNER_EMAIL": "you@gmail.com"}


def test_read_env_handles_export_and_quotes(home):
    (home / ".env").write_text("export A='1'\nB = \"two words\"\n\n# C=3\nnot a setting\n")
    assert live.read_env() == {"A": "1", "B": "two words"}


def test_env_file_wins_over_the_terminal(home, monkeypatch):
    monkeypatch.setenv("USE_REAL_GOOGLE", "0")
    (home / ".env").write_text("USE_REAL_GOOGLE=1\n")
    live.load_env()
    assert live.os.environ["USE_REAL_GOOGLE"] == "1"


def test_setup_saves_settings_and_moves_old_databases(home, monkeypatch):
    for name in ("undo.db", "outbox.db"):
        (home / name).write_text("old")
    monkeypatch.setattr(live, "_token_exists", lambda: True)
    logins = []
    values = live.setup(ask=answers("", "Varuni@Gmail.com, aryan@gmail.com,you@gmail.com", "", "y"),
                        login=lambda: logins.append(1), owner_of=lambda: "You@gmail.com")
    assert logins == [1]
    assert values["USE_REAL_GOOGLE"] == "1"
    assert values["OWNER_EMAIL"] == values["CTRLZ_OWNER_EMAIL"] == "you@gmail.com"
    assert values["CTRLZ_KNOWN_CONTACTS"] == "varuni@gmail.com,aryan@gmail.com"
    assert values["CTRLZ_ALLOW_LOCAL_LINKS"] == "1" and "APP_URL" not in values
    assert len(values["SIGNING_SECRET"]) == 48
    assert values["CTRLZ_GOOGLE_LOGIN"] == date.today().isoformat()
    assert not (home / "undo.db").exists() and not (home / "outbox.db").exists()
    moved = sorted(p.name for p in (home / "old_databases").glob("*/*"))
    assert moved == ["outbox.db", "undo.db"]


def test_setup_keeps_secret_refuses_sample_addresses_and_takes_public_link(home, monkeypatch):
    (home / ".env").write_text("SIGNING_SECRET=keep-me\nCTRLZ_GOOGLE_LOGIN=2026-11-28\n")
    monkeypatch.setattr(live, "_token_exists", lambda: True)
    logins = []
    values = live.setup(ask=answers("n", "varuni@test.com", "varuni@gmail.com", "2",
                                    "http://localhost:8501", "https://ctrlz.example.org/"),
                        login=lambda: logins.append(1), owner_of=lambda: "you@gmail.com")
    assert logins == []                                  # said no to a fresh login
    assert values["SIGNING_SECRET"] == "keep-me"
    assert values["CTRLZ_GOOGLE_LOGIN"] == "2026-11-28"  # unchanged without a new login
    assert values["CTRLZ_KNOWN_CONTACTS"] == "varuni@gmail.com"
    assert values["APP_URL"] == "https://ctrlz.example.org"
    assert values["CTRLZ_ALLOW_LOCAL_LINKS"] == "0"


def test_setup_logs_in_when_there_is_no_login_yet(home, monkeypatch):
    monkeypatch.setattr(live, "_token_exists", lambda: False)
    logins = []
    live.setup(ask=answers("varuni@gmail.com", ""), login=lambda: logins.append(1),
               owner_of=lambda: "you@gmail.com")
    assert logins == [1]


def test_a_cut_off_public_address_is_refused(home, monkeypatch):
    """Seen live, Nov 30: the pasted ngrok address lost '.ngrok-free.dev'."""
    assert live.public_address_problem("https://haven-effort-showroom.ngrok-free.dev") is None
    assert "no domain ending" in live.public_address_problem("https://haven-effort-showroom")
    assert "https://" in live.public_address_problem("http://x.ngrok-free.dev")
    assert "not this computer" in live.public_address_problem("https://localhost.localhost")
    monkeypatch.setattr(live, "_token_exists", lambda: True)
    values = live.setup(ask=answers("n", "varuni@gmail.com", "2", "https://haven-effort-showroom",
                                    "https://haven-effort-showroom.ngrok-free.dev"),
                        login=lambda: None, owner_of=lambda: "you@gmail.com")
    assert values["APP_URL"] == "https://haven-effort-showroom.ngrok-free.dev"


def test_check_flags_a_cut_off_public_address(home, monkeypatch):
    (home / ".env").write_text("USE_REAL_GOOGLE=1\nAPP_URL=https://haven-effort-showroom\n")
    monkeypatch.setattr(live, "login_problem", lambda: "Not logged in")
    lines = []
    assert live.check(out=lines.append) is False
    assert any("[!!] APP_URL https://haven-effort-showroom won't work" in l for l in lines)


def test_fake_actions_are_found(home):
    from shared import db
    conn = db.connect(home / "undo.db")
    rows = [("a1", "evt_demo", '["varuni@test.com"]'), ("a2", "4k2j9xq0abc", '["varuni@gmail.com"]')]
    for action_id, target, people in rows:
        conn.execute("INSERT INTO actions VALUES (?, '2026-11-27', 'calendar.cancel_event', ?, "
                     "NULL, NULL, ?, 'clear my friday', 'done')", (action_id, target, people))
    conn.commit()
    conn.close()
    assert live.fake_actions() == 1


def test_check_without_settings_says_run_setup(home):
    lines = []
    assert live.check(out=lines.append) is False
    assert "setup" in lines[-1]


def test_check_reports_each_problem(home, monkeypatch):
    (home / ".env").write_text("USE_REAL_GOOGLE=1\nOWNER_EMAIL=you@gmail.com\n"
                               "CTRLZ_KNOWN_CONTACTS=varuni@gmail.com\nSIGNING_SECRET=s\n"
                               "CTRLZ_ALLOW_LOCAL_LINKS=1\nCTRLZ_GOOGLE_LOGIN=2000-01-01\n")
    monkeypatch.setattr(live, "login_problem", lambda: None)
    monkeypatch.setattr(live, "google_owner", lambda: "someone@gmail.com")
    lines = []
    assert live.check(out=lines.append) is False
    text = "\n".join(lines)
    assert "[ok] owner: you@gmail.com" in text
    assert "[!!] logged in as someone@gmail.com, but OWNER_EMAIL is you@gmail.com" in text
    assert "log in again with setup" in text


def test_check_all_good(home, monkeypatch):
    today = date.today().isoformat()
    (home / ".env").write_text("USE_REAL_GOOGLE=1\nOWNER_EMAIL=you@gmail.com\n"
                               "CTRLZ_KNOWN_CONTACTS=varuni@gmail.com\nSIGNING_SECRET=s\n"
                               f"CTRLZ_ALLOW_LOCAL_LINKS=1\nCTRLZ_GOOGLE_LOGIN={today}\n")
    monkeypatch.setattr(live, "login_problem", lambda: None)
    monkeypatch.setattr(live, "google_owner", lambda: "you@gmail.com")
    monkeypatch.setattr(live.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(live, "connected_entry", lambda: None)
    lines = []
    assert live.check(out=lines.append) is True, "\n".join(lines)


def test_claude_config_points_at_this_python_and_the_launcher():
    server = json.loads(json.dumps(live.claude_config()))["mcpServers"]["ctrl-z"]
    assert server["command"] == sys.executable
    assert server["args"][1] == "server"
    assert Path(server["args"][0]).name == "live.py" and Path(server["args"][0]).exists()


def test_server_reads_env_and_prints_nothing_to_stdout(home, monkeypatch, capsys):
    (home / ".env").write_text("USE_REAL_GOOGLE=0\nSIGNING_SECRET=s\n")
    started = []
    monkeypatch.setattr(live.runpy, "run_module",
                        lambda name, **kw: started.append((name, live.os.environ["SIGNING_SECRET"])))
    monkeypatch.setattr(live.sys, "argv", ["live.py", "server"])
    live.serve()
    assert started == [("core.mcp_server", "s")]
    assert capsys.readouterr().out == ""


def test_server_refuses_to_start_with_an_expired_login(home, monkeypatch, capsys):
    (home / ".env").write_text("USE_REAL_GOOGLE=1\n")
    monkeypatch.setattr(live, "login_problem", lambda: "The Google login expired")
    monkeypatch.setattr(live.runpy, "run_module", lambda *a, **k: pytest.fail("started anyway"))
    with pytest.raises(SystemExit):
        live.serve()
    out = capsys.readouterr()
    assert out.out == "" and "login expired" in out.err


def test_run_module_passes_arguments(home, monkeypatch):
    (home / ".env").write_text("USE_REAL_GOOGLE=0\n")
    seen = []
    monkeypatch.setattr(live.runpy, "run_module",
                        lambda name, **kw: seen.append((name, list(live.sys.argv))))
    monkeypatch.setattr(live.sys, "argv", ["live.py"])
    assert live.main(["approvals", "deny", "held_1"]) == 0
    assert seen == [("google_tools.approvals", ["google_tools.approvals", "deny", "held_1"])]


def test_unknown_command_shows_help(capsys):
    assert live.main(["fly"]) == 2
    assert "python google_tools/live.py setup" in capsys.readouterr().out


# ---------- connecting Claude Desktop ----------
def test_claude_folders_on_each_computer(tmp_path):
    assert live._claude_folders("darwin", tmp_path, {}) == [
        tmp_path / "Library" / "Application Support" / "Claude"]
    assert live._claude_folders("linux", tmp_path, {}) == [tmp_path / ".config" / "Claude"]
    store = tmp_path / "Local" / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache" / "Roaming" / "Claude"
    store.mkdir(parents=True)
    env = {"APPDATA": str(tmp_path / "Roaming"), "LOCALAPPDATA": str(tmp_path / "Local")}
    assert live._claude_folders("win32", tmp_path, env) == [tmp_path / "Roaming" / "Claude", store]
    # only folders that exist get a config, so the Microsoft Store one wins here
    assert live.claude_config_paths(platform="win32", home=tmp_path, env=env) == [
        store / "claude_desktop_config.json"]
    # newer Claude Desktop keeps its files in Local\Claude-Data\claude_<id>; that comes first
    data = tmp_path / "Local" / "Claude-Data" / "claude_pzs8sxrjxfjjc"
    data.mkdir(parents=True)
    (data / "config.json").write_text("{}")
    (tmp_path / "Local" / "Claude-Data" / "empty").mkdir()
    assert live._claude_folders("win32", tmp_path, env) == [
        data, tmp_path / "Roaming" / "Claude", store]
    assert live.claude_config_paths(platform="win32", home=tmp_path, env=env) == [
        data / "claude_desktop_config.json", store / "claude_desktop_config.json"]


def test_connect_creates_the_config(tmp_path):
    path = tmp_path / "Claude" / "claude_desktop_config.json"
    lines = []
    assert live.connect([path], out=lines.append) == [path]
    config = json.loads(path.read_text())
    assert config == live.claude_config()
    assert "Which ctrl-z tools do you have?" in lines[-1]


def test_connect_keeps_other_servers_and_settings_and_backs_up(tmp_path):
    path = tmp_path / "claude_desktop_config.json"
    old = {"preferences": {"theme": "dark"},
           "mcpServers": {"filesystem": {"command": "npx", "args": ["x"]},
                          "ctrl-z": {"command": "/old/python", "args": ["old"]}}}
    path.write_text(json.dumps(old))
    live.connect([path], out=lambda _: None, now=datetime(2026, 11, 27, 19, 30))
    config = json.loads(path.read_text())
    assert config["preferences"] == {"theme": "dark"}
    assert config["mcpServers"]["filesystem"] == old["mcpServers"]["filesystem"]
    assert config["mcpServers"]["ctrl-z"] == live.claude_config()["mcpServers"]["ctrl-z"]
    backup = tmp_path / "claude_desktop_config.json.backup-20261127-193000"
    assert json.loads(backup.read_text()) == old


def test_connect_leaves_a_broken_config_alone(tmp_path):
    path = tmp_path / "claude_desktop_config.json"
    path.write_text('{"mcpServers": {')
    lines = []
    assert live.connect([path], out=lines.append) == []
    assert path.read_text() == '{"mcpServers": {'
    assert "[!!]" in lines[0]


def test_check_sees_the_claude_desktop_connection(home, monkeypatch):
    (home / ".env").write_text("USE_REAL_GOOGLE=1\nOWNER_EMAIL=you@gmail.com\n")
    monkeypatch.setattr(live, "login_problem", lambda: "Not logged in")
    monkeypatch.setattr(live, "connected_entry",
                        lambda: live.claude_config()["mcpServers"]["ctrl-z"])
    lines = []
    live.check(out=lines.append)
    assert any("[ok] ctrl-z is in Claude Desktop's settings" in l for l in lines)


def test_logs_show_the_server_log_and_what_claude_says_about_it(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "_log_folders", lambda: [tmp_path / "a", tmp_path / "b"])
    lines = []
    live.show_logs(out=lines.append)
    assert lines[0].startswith("No Claude Desktop logs found")

    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "mcp.log").write_text("starting filesystem\nall good\n")
    lines = []
    live.show_logs(out=lines.append)
    assert "never mentions ctrl-z" in lines[0]

    (tmp_path / "b" / "mcp.log").write_text("starting filesystem\n[ctrl-z] Server transport closed\n")
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "mcp-server-ctrl-z.log").write_text(
        "\n".join(f"line {i}" for i in range(100)) + "\nModuleNotFoundError: No module named 'mcp'\n")
    lines = []
    live.show_logs(lines=3, out=lines.append)
    assert lines[1].endswith("No module named 'mcp'") and "line 98" in lines[1]
    assert lines[-1] == "[ctrl-z] Server transport closed"


def test_windows_logs_include_local_claude_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(live.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(live, "_claude_folders", lambda: [tmp_path / "Claude-Data" / "claude_x"])
    assert live._log_folders() == [tmp_path / "Claude" / "logs",
                                   tmp_path / "Claude-Data" / "claude_x" / "logs"]

def test_check_says_whether_corrections_join_the_recipients_thread(home, monkeypatch):
    from google_tools import google_auth
    (home / ".env").write_text("USE_REAL_GOOGLE=1\nOWNER_EMAIL=you@gmail.com\n")
    monkeypatch.setattr(live, "login_problem", lambda: None)
    monkeypatch.setattr(live, "google_owner", lambda: "you@gmail.com")
    monkeypatch.setattr(google_auth, "granted_scopes", lambda: google_auth.REQUIRED_SCOPES)
    lines = []
    live.check(out=lines.append)
    assert any(l.startswith("  [--] corrections may arrive as a separate email") for l in lines)
    monkeypatch.setattr(google_auth, "granted_scopes", lambda: google_auth.SCOPES)
    lines = []
    live.check(out=lines.append)
    assert any("[ok] can read sent emails' headers" in l for l in lines)

def test_setup_warns_when_claude_desktop_is_open(home, capsys):
    """Live: setup ran with Claude Desktop open, which then couldn't log anything."""
    class Stop(Exception):
        pass

    def stop(*_):
        raise Stop                                    # only the opening lines matter here
    with pytest.raises(Stop):
        live.setup(ask=stop, login=stop, owner_of=lambda: "you@gmail.com",
                   claude_running=lambda: True)
    assert "Claude Desktop is open" in capsys.readouterr().out
