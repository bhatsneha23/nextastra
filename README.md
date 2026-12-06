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

Inspect a DOCX and print its blueprint as JSON.

```sh
python scripts/analyze.py path/to/document.docx
```

The analyzer reads sections, styles used by the document, paragraphs and runs, tables, and pictures. It also returns a private map of blueprint IDs to Word XML nodes for future edits. Font fields describe direct settings on a run or style, and style references identify where to look for inherited values. The source file stays untouched.

Page numbers are estimates. If LibreOffice (`soffice`) is on PATH, the analyzer renders a temporary copy to PDF and matches body text to pages. Page numbers are null when conversion is unavailable or text cannot be matched. The edit plan defines action data only. The handler exposes placeholders for applying edits and validating output.
