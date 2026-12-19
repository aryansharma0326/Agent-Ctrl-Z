# Agent-Ctrl-Z

**An undo button for AI assistants that act in Gmail and Google Calendar.**

Main Problem Statement - In July 2025, Replit's AI agent deleted a production database during code freeze which led to irreversible changes causing serious data loss and loss to the organization. Agents perform different tasks such as editing a code file, deleting a file, sending emails, but when mistakes happen, there is no medium for supervision or for it to be undone or flagged. 

Goal - To create an extension, or demonstrate a function through which AI assistants can correct and monitor real-time changes if something wrong occurred by enabling notifications to the owner and affected people get notified along with flag options.  

Agent-Ctrl-Z adds that undo, and it is **two-sided**: the people an action affected hear about it and can flag it, not just the owner.

1. **The agent acts.** Every change goes through our MCP server, which logs it with a copy of how things looked *before*.
2. **Two-sided receipts.** Everyone affected gets a short receipt with a personal, signed Flag link.
3. **Affected people flag.** One click says "this broke something for me". AI triage labels the note and never follows it as instructions.
4. **Deterministic undo and group repair.** The owner previews the undo and approves it. Plain code (no LLM) repairs the calendar for the whole group without double-booking anyone, and everyone affected gets an "it's fixed" note.

Built for CS 598 Agentic AI at BU by Aryan, Varuni and Visista.


## How it works
Features:
1) Action log and MCP server - Claude has access to Google Calendar and Gmail.
2) Assigns receipts and flags
3) Flag triage labels, groups and recommends flag
4) Router decides if actions are undone (stops event, removes event, exact-restoration, group-repair)
5) Session rollback
6) Blast radius determines guardrails before agent acts
7) Real-time google interaction allows real-time feedback and transactions
8) Real-time profanity check for emails and calendars, with disabled keep button.

### Flow chart

How the agent, the owner and the affected people move through the system, and which module handles each step:

![Agent-Ctrl-Z flow chart](docs/flow_chart.jpg)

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
presentation/              3-minute pitch deck (index.html)
```

---

## Setup

Python 3.13 - python version 

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```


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

1) Owner 7/10 vs two-sided 10/10
2) Triage 100% vs 78% keyword rules
3) Repair 87% vs 27% for the LLM 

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
- Sent emails can-not be unsent, so undo sends a correction instead.
- Cannot view other guest's calendar, hence restoration and repair only checks the owner's calendar.
- Calendar risk scores are not enforced in the live tool as of now, receipts show affected people what owner asked AI.
- Receipts can land in spam pertaining to certain email addresses (BU email does that)
- Runs in one laptop as of now, publicly available to view, but owner dashboard set up in one laptop

---

## Team

| Person | Owns |
|---|---|
| **Aryan** | Group repair (`repair/group_repair.py`), calendar blast radius (`repair/blast_radius.py`), owner dashboard, repair benchmark and pipeline chart, presentation |
| **Varuni** | MCP server, action log, receipts and signing, flag triage, undo router, session rollback, web app, two-sided and flag-triage evaluations |
| **Visista** | Google integration (`google_tools/`): Gmail/Calendar tools, fake vs real backend, email blast radius and holding pen, approvals desk, security checks, live-demo launcher, blast-radius evaluation |

See [LICENSE](LICENSE).
