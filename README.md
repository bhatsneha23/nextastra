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

Page numbers are estimates. If LibreOffice (`soffice`) is on PATH, the analyzer renders a temporary copy to PDF and matches body text to pages. Page numbers are null when conversion is unavailable or text cannot be matched.

Use `--compact` for a short body view or `-o blueprint.json` to save UTF-8 JSON. Header and footer paragraphs have separate IDs, and their displayed text shows field codes such as `{PAGE}`.

Apply a hand-written edit plan to a separate DOCX.

```sh
python scripts/apply.py path/to/input.docx samples/example_edit_plan.json path/to/output.docx
```

Use IDs from the original blueprint throughout a plan. Image paths in plans are relative to your working directory. Image widths use inches. For an inline image swap, `keep_aspect_ratio: true` keeps the displayed width and adjusts the height. To edit ordinary text in a header or footer paragraph that also contains a field, set `allow_field_overwrite: true` on the plan. The field remains intact.


The DOCX handler checks the plan before editing. It rejects plans that delete more than 30% of the non-empty body elements. Before publishing a saved copy, it reopens the document and checks its body, page margins, headers, footers, and field codes against the expected result. An invalid plan or failed output check leaves any existing output file in place.
