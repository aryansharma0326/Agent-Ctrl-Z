"""python -m web  ->  the Ctrl-Z web app at http://localhost:8000 (WEB_PORT to change)."""
import os
import webbrowser

import uvicorn

port = int(os.environ.get("WEB_PORT", "8000"))
print(f"Ctrl-Z is running at http://localhost:{port}  (Ctrl+C to stop)")
if os.environ.get("WEB_NO_BROWSER") != "1":
    webbrowser.open(f"http://localhost:{port}")
uvicorn.run("web.server:app", host="127.0.0.1", port=port, log_level="warning")
