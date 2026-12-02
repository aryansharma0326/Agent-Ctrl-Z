"""OWNER: Visista
One launcher for the live demo on the real Google account. It runs every part of the
system with the SAME settings, kept in .env in the repo root (git ignores that file).

Why: the Streamlit app, the MCP server that Claude starts, and the approvals desk must
agree on USE_REAL_GOOGLE, OWNER_EMAIL and SIGNING_SECRET. If they don't, Flag links fail
their signature check and undo talks to the fake calendar instead of Google. Claude
starts the server itself, so it never sees settings typed into your terminal; this
launcher reads .env every time instead.

Run it by its path, from the repo folder:

    python google_tools/live.py setup       once: Google login, your settings, empty databases
    python google_tools/live.py check       before each run: is everything ready?
    python google_tools/live.py connect     add the server to Claude Desktop (no menus needed)
    python google_tools/live.py claude      the same by hand, or for Claude Code
    python google_tools/live.py logs        the server's error log from Claude Desktop
    python google_tools/live.py app         the dashboard, Flag page and flag inbox
    python google_tools/live.py approvals [approve|deny <id>]   emails waiting for you
    python google_tools/live.py run <module> [args]   any other tool with the same settings,
                                                       e.g. run google_tools.check_security
    python google_tools/live.py server      the MCP server: Claude runs this, not you
"""
from __future__ import annotations

import importlib.util
import json
import os
import runpy
import secrets
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
if sys.path and Path(sys.path[0] or ".").resolve() == ROOT / "google_tools":
    sys.path[0] = str(ROOT)          # run by path: import google_tools.x, not x
elif str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ENV_FILE = ROOT / ".env"
DATABASES = ("undo.db", "outbox.db", "security.db")
SERVER_NAME = "ctrl-z"
APP_PORT = 8501                      # receipts link here unless APP_URL is set
LOGIN_DAYS = 7                       # Google ends a testing-mode login 7 days after consent
SAMPLE_DOMAINS = ("@test.com", "@example.com")

NEXT_STEPS = """
Next:
  python google_tools/live.py check     everything should say [ok]
  python google_tools/live.py connect   connect Claude Desktop to the server (once)
  python google_tools/live.py app       leave it running in its own terminal window"""

RESTART_STEPS = """
Now start Claude Desktop again (it must have been fully closed while you ran this, or it may
write its old settings back when it closes: in that case close it fully and run connect again).
  Fully close:  Windows: Ctrl+Shift+Esc > Claude > End task.  Mac: Cmd+Q.
Check:  Settings > Desktop app > Manage (next to Extensions) > Local MCP servers: ctrl-z, running.
        (Older Claude Desktop: Settings > Developer.)
Then start a new chat and ask:  Which ctrl-z tools do you have?
Claude should list 12 tools, such as cancel_event, send_email and preview_undo.
If a Mac pop-up asks whether Claude may access a folder, click Allow.
If ctrl-z shows an error, or isn't listed:  python google_tools/live.py logs"""


def public_address_problem(url: str) -> str | None:
    """None if url can be a public https address for the app, else what's wrong. (Seen
    live, Nov 30: a pasted ngrok address lost its '.ngrok-free.dev', and every receipt
    was refused as an invalid link.)"""
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https":
        return "it has to start with https://"
    if not host or "." not in host:
        return (f"'{host or url}' has no domain ending; paste the whole address, "
                "e.g. https://your-name.ngrok-free.dev")
    if host == "localhost" or host.endswith((".local", ".localhost")) or host.startswith("127."):
        return "it has to be a public address, not this computer"
    return None


# ---------- .env ----------
def _parse(line: str) -> tuple[str, str] | None:
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        return None
    key, _, value = line.removeprefix("export ").partition("=")
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return key.strip(), value


def read_env(path: Path | None = None) -> dict[str, str]:
    path = path or ENV_FILE
    if not path.exists():
        return {}
    pairs = (_parse(line) for line in path.read_text().splitlines())
    return dict(p for p in pairs if p)


def update_env(updates: dict[str, str | None], path: Path | None = None) -> None:
    """Set these keys in .env (None removes one). Every other line stays as it is,
    e.g. the API keys the benchmark reads from the same file."""
    path = path or ENV_FILE
    lines = path.read_text().splitlines() if path.exists() else []
    out, seen = [], set()
    for line in lines:
        parsed = _parse(line)
        if parsed and parsed[0] in updates:
            key = parsed[0]
            if key not in seen and updates[key] is not None:
                out.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            out.append(line)
    new = [k for k, v in updates.items() if k not in seen and v is not None]
    if new and not lines:
        out.append("# Live demo settings (python google_tools/live.py). Git ignores this file.")
    out += [f"{k}={updates[k]}" for k in new]
    path.write_text("\n".join(out) + "\n")


def load_env(path: Path | None = None) -> dict[str, str]:
    """Put .env into this program's settings. .env wins over anything typed in the
    terminal, so every part of the system runs with the same values."""
    values = read_env(path)
    os.environ.update(values)
    return values


# ---------- Google login ----------
def _token_exists() -> bool:
    from google_tools import google_auth
    return google_auth.TOKEN_FILE.exists()


def login_problem() -> str | None:
    """None if the saved Google login works, otherwise what's wrong. Never opens a browser
    (a login page started by the server would hang Claude)."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google_tools import google_auth
    try:
        creds = google_auth._saved_credentials()
    except Exception as exc:
        return f"token.json can't be read ({exc}). Run: python google_tools/live.py setup"
    if creds is None:
        return "Not logged in to Google. Run: python google_tools/live.py setup"
    if not creds.refresh_token:
        return "This Google login can't renew itself. Run setup and log in again."
    if not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError:
            return ("The Google login expired (they last 7 days). "
                    "Run: python google_tools/live.py setup")
        except Exception as exc:
            return f"Couldn't reach Google to renew the login ({exc}). Check the internet."
        google_auth.save_credentials(creds)
    return None


def fresh_login() -> None:
    """Log in again, always with the consent screen, so Google issues a new refresh
    token and its 7-day clock starts today."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google_tools import google_auth
    if not google_auth.CREDENTIALS_FILE.exists():
        raise SystemExit(f"Missing {google_auth.CREDENTIALS_FILE.name} in the repo folder: "
                         "download it from Google Auth platform > Clients first.")
    flow = InstalledAppFlow.from_client_secrets_file(str(google_auth.CREDENTIALS_FILE),
                                                     google_auth.SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    google_auth.save_credentials(creds)
    google_auth.calendar_service.cache_clear()
    google_auth.gmail_service.cache_clear()


def google_owner() -> str:
    """The email address of the Google account we're logged in as."""
    os.environ["USE_REAL_GOOGLE"] = "1"
    from google_tools import google_api
    google_api._owner = None
    return google_api.owner_email().strip().lower()


# ---------- databases ----------
def old_databases() -> list[Path]:
    return [ROOT / name for name in DATABASES if (ROOT / name).exists()]


def move_old_databases(now: datetime | None = None) -> Path | None:
    """Move undo.db, outbox.db and security.db aside (nothing is deleted)."""
    found = old_databases()
    if not found:
        return None
    folder = ROOT / "old_databases" / (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    for path in found:
        shutil.move(str(path), str(folder / path.name))
    return folder


def fake_actions() -> int:
    """Actions in undo.db that came from the fake calendar. Undoing one of these on
    real Google can only fail, so the dashboard should start without them."""
    path = ROOT / "undo.db"
    if not path.exists():
        return 0
    try:
        with closing(sqlite3.connect(path)) as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM actions WHERE target_id LIKE 'evt!_%' ESCAPE '!' "
                "OR target_id LIKE 'msg!_%' ESCAPE '!' OR affected_people LIKE '%@test.com%' "
                "OR affected_people LIKE '%@example.com%'").fetchone()[0]
    except sqlite3.Error:
        return 0


# ---------- setup ----------
def _yes(ask: Callable[[str], str], question: str, default: bool = True) -> bool:
    answer = ask(question).strip().lower()
    return default if not answer else answer.startswith("y")


def claude_desktop_running() -> bool:
    """True if Claude Desktop is open on this Mac or Windows computer (False if unsure)."""
    try:
        if sys.platform == "darwin":
            return subprocess.run(["pgrep", "-x", "Claude"], capture_output=True).returncode == 0
        if sys.platform.startswith("win"):
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Claude.exe"],
                                 capture_output=True, text=True).stdout
            return "Claude.exe" in out
    except Exception:
        pass
    return False


def setup(ask: Callable[[str], str] = input, login: Callable[[], None] = fresh_login,
          owner_of: Callable[[], str] = google_owner,
          claude_running: Callable[[], bool] = claude_desktop_running) -> dict[str, str]:
    print("Live demo setup. Quit Claude Desktop first if it's open, so nothing is using "
          "the databases.\n")
    if claude_running():
        # Live: setup moved the databases while Claude Desktop held the old ones open,
        # so every action after that failed with "attempt to write a readonly database".
        print("   WARNING: Claude Desktop is open. Quit it now (Mac: Cmd+Q, Windows: End task),\n"
              "   or its Ctrl-Z server keeps using the old databases and can't log anything.\n")
    current = read_env()
    updates: dict[str, str | None] = {}

    print("1. Google login")
    if not _token_exists() or _yes(ask, "   Log in to Google again now? A login lasts 7 days, "
                                        "so a fresh one covers the demo. [Y/n] "):
        print("   Your browser opens: log in as the owner account, tick EVERY box Google shows, "
              "and allow access.")
        login()
        updates["CTRLZ_GOOGLE_LOGIN"] = date.today().isoformat()
    owner = owner_of().strip().lower()
    print(f"   The agent works for: {owner}\n")
    updates.update(USE_REAL_GOOGLE="1", OWNER_EMAIL=owner, CTRLZ_OWNER_EMAIL=owner)

    print("2. Known contacts")
    known_now = current.get("CTRLZ_KNOWN_CONTACTS", "")
    while True:
        hint = f" [{known_now}]" if known_now else ""
        answer = ask(f"   Your teammates' real email addresses, separated by commas{hint}: ")
        emails = [e.strip().lower() for e in (answer.strip() or known_now).split(",") if e.strip()]
        bad = [e for e in emails if "@" not in e or e.endswith(SAMPLE_DOMAINS)]
        if emails and not bad:
            break
        print("   Please give real addresses like name@gmail.com (not @test.com or @example.com).")
    updates["CTRLZ_KNOWN_CONTACTS"] = ",".join(e for e in emails if e != owner)

    print("\n3. Where will people open the Flag links in their receipts?\n"
          "   1 = on this laptop (rehearsing alone, or everyone at your laptop)\n"
          "   2 = on their own phones or laptops (needs a public web address for the app)")
    if ask("   Choose 1 or 2 [1]: ").strip() == "2":
        while True:
            url = ask("   Public address of the app, starting with https:// : ").strip().rstrip("/")
            problem = public_address_problem(url)
            if problem is None:
                break
            print(f"   That doesn't work: {problem}.")
        updates.update(APP_URL=url, CTRLZ_ALLOW_LOCAL_LINKS="0")
    else:
        updates.update(APP_URL=None, CTRLZ_ALLOW_LOCAL_LINKS="1")

    updates["SIGNING_SECRET"] = current.get("SIGNING_SECRET") or secrets.token_hex(24)
    update_env(updates)
    print(f"\n   Saved your settings in {ENV_FILE.name}.")

    found = old_databases()
    if found:
        names = ", ".join(p.name for p in found)
        print("\n4. Old test databases")
        if _yes(ask, f"   Move {names} aside, so the dashboard starts empty? [Y/n] "):
            folder = move_old_databases()
            print(f"   Moved to {folder.relative_to(ROOT)} (nothing deleted).")
    print(NEXT_STEPS)
    return read_env()


# ---------- check ----------
def check(out: Callable[[str], None] = print) -> bool:
    values = load_env()
    ok = True

    def line(good: bool, text: str) -> None:
        nonlocal ok
        ok = ok and good
        out(f"  [{'ok' if good else '!!'}] {text}")

    out("Settings (.env)")
    if not values:
        out("  [!!] No settings yet. Run: python google_tools/live.py setup")
        return False
    real = values.get("USE_REAL_GOOGLE") == "1"
    line(real, "real Google" if real else "USE_REAL_GOOGLE isn't 1: everything would use the "
                                          "fake calendar")
    owner = values.get("OWNER_EMAIL", "").lower()
    line(bool(owner), f"owner: {owner or 'missing'}")
    known = [e for e in values.get("CTRLZ_KNOWN_CONTACTS", "").split(",") if e.strip()]
    line(bool(known), f"known contacts: {', '.join(known) or 'none'}")
    line(bool(values.get("SIGNING_SECRET")), "signing secret is set"
         if values.get("SIGNING_SECRET") else "signing secret missing")
    if values.get("APP_URL"):
        problem = public_address_problem(values["APP_URL"])
        line(problem is None, f"Flag links open at {values['APP_URL']}" if problem is None
             else f"APP_URL {values['APP_URL']} won't work ({problem}): run setup")
    else:
        local = values.get("CTRLZ_ALLOW_LOCAL_LINKS") == "1"
        line(local, f"Flag links open on this laptop (http://localhost:{APP_PORT})" if local
             else "receipts would be refused (localhost links): run setup")

    out("Google")
    problem = login_problem()
    line(problem is None, problem or "logged in")
    if problem is None:
        actual = google_owner()
        line(actual == owner, f"account: {actual}" if actual == owner
             else f"logged in as {actual}, but OWNER_EMAIL is {owner}: run setup")
    if problem is None:
        from google_tools import google_auth
        if google_auth.METADATA_SCOPE in google_auth.granted_scopes():
            out("  [ok] can read sent emails' headers, so corrections join the recipients' thread")
        else:
            out("  [--] corrections may arrive as a separate email for recipients: run setup, "
                "log in again and tick every box")
    if values.get("CTRLZ_GOOGLE_LOGIN"):
        ends = date.fromisoformat(values["CTRLZ_GOOGLE_LOGIN"]) + timedelta(days=LOGIN_DAYS)
        left = (ends - date.today()).days
        line(left >= 2, f"login stops working around {ends:%b} {ends.day}"
             + ("" if left >= 2 else ": log in again with setup"))
    else:
        out("  [--] login date unknown: run setup and log in fresh, so you know it lasts")

    out("Programs")
    for name in ("streamlit", "mcp"):
        found = importlib.util.find_spec(name) is not None
        line(found, f"{name} installed" if found
             else f"{name} missing: pip install -r requirements.txt")

    out("Claude Desktop")
    entry, wanted = connected_entry(), claude_config()["mcpServers"][SERVER_NAME]
    if entry == wanted:
        out(f"  [ok] {SERVER_NAME} is in Claude Desktop's settings (restart Claude after changes)")
    elif entry:
        out(f"  [--] {SERVER_NAME} is in Claude Desktop's settings but points elsewhere: "
            "run python google_tools/live.py connect")
    else:
        out(f"  [--] {SERVER_NAME} isn't in Claude Desktop's settings yet: run "
            "python google_tools/live.py connect (skip if you use Claude Code)")

    out("Databases")
    fake = fake_actions()
    line(fake == 0, "no fake-calendar actions in undo.db" if fake == 0 else
         f"undo.db has {fake} actions from the fake calendar: run setup and move the old "
         "databases aside")
    out("\nReady." if ok else "\nFix the [!!] lines, then run check again.")
    return ok


# ---------- Claude ----------
def claude_config() -> dict:
    return {"mcpServers": {SERVER_NAME: {
        "command": sys.executable,
        "args": [str(ROOT / "google_tools" / "live.py"), "server"]}}}


def _claude_folders(platform: str | None = None, home: Path | None = None,
                    env: dict | None = None) -> list[Path]:
    """Where Claude Desktop keeps its files on this computer (config and logs)."""
    platform, home, env = platform or sys.platform, home or Path.home(), env or os.environ
    if platform == "darwin":
        return [home / "Library" / "Application Support" / "Claude"]
    if platform == "win32":
        local = Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local")
        folders = []
        data = local / "Claude-Data"   # newer Claude Desktop: Claude-Data\claude_<id>\
        if data.exists():
            folders += sorted(p for p in data.iterdir() if p.is_dir() and any(
                (p / name).exists() for name in ("config.json", "claude_desktop_config.json")))
        folders.append(Path(env.get("APPDATA") or home / "AppData" / "Roaming") / "Claude")
        packages = local / "Packages"
        if packages.exists():          # older Microsoft Store installs keep their files here
            folders += sorted(packages.glob("*Claude*/LocalCache/Roaming/Claude"))
        return folders
    return [home / ".config" / "Claude"]


def claude_config_paths(**where) -> list[Path]:
    """claude_desktop_config.json wherever Claude Desktop is installed (the first
    folder if none exists yet)."""
    folders = _claude_folders(**where)
    found = [f for f in folders if f.exists()] or folders[:1]
    return [f / "claude_desktop_config.json" for f in found]


def _read_config(path: Path) -> dict:
    """Claude Desktop's config, or {} if there is none yet. Raises ValueError if broken."""
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return {}
    config = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or not isinstance(config.get("mcpServers", {}), dict):
        raise ValueError("it isn't the usual {\"mcpServers\": {...}} layout")
    return config


def connect(paths: list[Path] | None = None, out: Callable[[str], None] = print,
            now: datetime | None = None) -> list[Path]:
    """Add (or update) the ctrl-z server in Claude Desktop's config. Every other server
    and setting in that file stays; the old file is kept as a backup next to it."""
    entry = claude_config()["mcpServers"][SERVER_NAME]
    done = []
    for path in paths or claude_config_paths():
        try:
            config = _read_config(path)
        except ValueError as exc:
            out(f"  [!!] {path} couldn't be read ({exc}), so it wasn't changed. "
                "Send it to Visista to fix.")
            continue
        if path.exists():
            stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
            shutil.copy2(path, path.with_name(f"{path.name}.backup-{stamp}"))
        path.parent.mkdir(parents=True, exist_ok=True)
        config.setdefault("mcpServers", {})[SERVER_NAME] = entry
        path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        done.append(path)
        out(f"  [ok] Added {SERVER_NAME} to {path}")
    if done:
        out(RESTART_STEPS)
    return done


def connected_entry() -> dict | None:
    """The ctrl-z entry in Claude Desktop's config, if it has one."""
    for path in claude_config_paths():
        try:
            entry = _read_config(path).get("mcpServers", {}).get(SERVER_NAME)
        except (ValueError, OSError):
            continue
        if entry:
            return entry
    return None


def _log_folders() -> list[Path]:
    """Where Claude Desktop writes its logs on this computer."""
    home = Path.home()
    if sys.platform == "darwin":
        return [home / "Library" / "Logs" / "Claude"]
    folders = [f / "logs" for f in _claude_folders()]
    if sys.platform == "win32":          # newer Claude Desktop: AppData\Local\Claude\logs
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        folders.insert(0, local / "Claude" / "logs")
    return folders


def _newest(paths: list[Path]) -> Path | None:
    found = [p for p in paths if p.exists()]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def _tail(path: Path, lines: int) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]


def show_logs(lines: int = 40, out: Callable[[str], None] = print) -> None:
    """Why the server didn't start, if it didn't: its own log, and what Claude Desktop's
    general MCP log says about it."""
    folders = _log_folders()
    server_log = _newest([f / f"mcp-server-{SERVER_NAME}.log" for f in folders])
    general = _newest([f / "mcp.log" for f in folders])
    if server_log:
        out(f"Last lines of {server_log}:\n")
        out("\n".join(_tail(server_log, lines)))
    if general:
        mentions = [l for l in _tail(general, 2000) if SERVER_NAME in l][-15:]
        if mentions:
            out(f"\nWhat {general} says about {SERVER_NAME}:\n")
            out("\n".join(mentions))
        elif not server_log:
            out(f"{general} never mentions {SERVER_NAME}: Claude Desktop hasn't read a config "
                f"with {SERVER_NAME} in it. Close Claude fully (Task Manager > Claude > End "
                "task), run connect, then open Claude again.")
    if not server_log and not general:
        out(f"No Claude Desktop logs found (looked in {', '.join(str(f) for f in folders)}). "
            "Close Claude fully, run connect, open Claude, then try again.")


def show_claude(out: Callable[[str], None] = print) -> None:
    script = ROOT / "google_tools" / "live.py"
    out(f"""Easiest:  python google_tools/live.py connect   (writes Claude Desktop's config for you)

By hand, in Claude Desktop
  1. Open the APP's settings, not the settings inside the chat window:
     Mac: the Claude menu in the menu bar at the very top of the screen > Settings...
     Then Developer (left side) > Edit Config. That opens claude_desktop_config.json.
  2. Put this in it. If the file already has "mcpServers", add only the "{SERVER_NAME}" part
     inside it (mind the commas):

{json.dumps(claude_config(), indent=2)}

  3. Quit Claude Desktop completely (not just the window) and open it again.
     Settings > Developer should show {SERVER_NAME} as running.
  4. In a new chat, switch off Claude's own Gmail / Google Calendar connectors if they're
     on, so Claude uses {SERVER_NAME}'s tools (only those are logged and can be undone).

Claude Code (instead of Claude Desktop), from the repo folder:
  claude mcp add {SERVER_NAME} -- "{sys.executable}" "{script}" server

The server reads .env itself. After changing .env, restart Claude.""")


# ---------- running things ----------
def serve() -> None:
    """Claude runs this. stdout belongs to Claude's MCP connection: never print to it."""
    os.chdir(ROOT)
    load_env()
    if os.environ.get("USE_REAL_GOOGLE") == "1":
        problem = login_problem()
        if problem:
            print(f"Agent Ctrl-Z server not started: {problem}", file=sys.stderr)
            raise SystemExit(1)
    sys.argv = ["core.mcp_server"]
    runpy.run_module("core.mcp_server", run_name="__main__", alter_sys=True)


def app() -> int:
    values = load_env()
    where = values.get("APP_URL") or f"http://localhost:{APP_PORT}"
    print(f"Starting the app for {values.get('OWNER_EMAIL', '?')} "
          f"({'real Google' if values.get('USE_REAL_GOOGLE') == '1' else 'FAKE calendar'}). "
          f"Flag links open at {where}. Stop with Ctrl+C.\n"
          "Don't use 'Reload demo data' on the dashboard: it wipes the action log.\n")
    return subprocess.call([sys.executable, "-m", "streamlit", "run", str(ROOT / "app.py"),
                            "--server.port", str(APP_PORT)], cwd=ROOT)


def run_module(module: str, args: list[str]) -> None:
    os.chdir(ROOT)
    load_env()
    sys.argv = [module, *args]
    runpy.run_module(module, run_name="__main__", alter_sys=True)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command, rest = (argv[0], argv[1:]) if argv else ("help", [])
    if command == "setup":
        setup()
    elif command == "check":
        return 0 if check() else 1
    elif command == "connect":
        return 0 if connect() else 1
    elif command == "claude":
        show_claude()
    elif command == "logs":
        show_logs()
    elif command == "app":
        return app()
    elif command == "server":
        serve()
    elif command == "approvals":
        run_module("google_tools.approvals", rest)
    elif command == "run" and rest:
        run_module(rest[0], rest[1:])
    else:
        if command not in ("help", "-h", "--help"):
            print(f"Unknown command: {' '.join(argv)}\n")
        print(__doc__)
        return 0 if command in ("help", "-h", "--help") else 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())