# DOCX editing POC

Requires Python 3.11 or later. Run these commands from the repository root.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
python -m uvicorn backend.app.main:app
```

GET `/health` reports API health. Settings come from environment variables or an optional `.env` file. The default database URL points to local SQLite. Setup requires no API keys.
