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

## Chat API

The API creates its tables at startup using SQLAlchemy `create_all`. It uses SQLite at `./app.db` by default. For PostgreSQL, create the database first and set `DATABASE_URL` to a `postgresql://` connection URL. Uploaded originals and generated versions live in separate directories under `STORAGE_DIR` (default `uploads`). The default per-file limit is 10 MiB and can be changed with `MAX_UPLOAD_BYTES`.

The default planner is a keyless FakeLLM. It returns an empty plan unless you inject plans in tests or set `FAKE_EDIT_PLAN` to a JSON plan. Set `LLM_PROVIDER=openai` and provide `OPENAI_API_KEY` to enable the OpenAI planner. Research uses an in-memory vector store and a fake web search by default. Set `TAVILY_API_KEY` to enable web search. To enable Pinecone, set `PINECONE_INDEX_HOST` and `PINECONE_API_KEY` for a dedicated index configured with dimension 512 and cosine similarity. Pinecone uses a temporary namespace per request.

### Upload, edit, and download without keys

Start the API from the repository root. On Windows PowerShell, activate the environment with `.\.venv\Scripts\Activate.ps1` and set variables with `$env:NAME = "value"`. These examples use Bash and curl.

```sh
export FAKE_EDIT_PLAN='{"actions":[{"action":"set_text","element_id":"p_1","text":"Updated first paragraph"}]}'
python -m uvicorn backend.app.main:app
```

In another terminal, replace `input.docx` with a DOCX that has a body paragraph.

```sh
BASE=http://127.0.0.1:8000
SESSION_ID=$(curl -fsS -X POST "$BASE/sessions" | python -c 'import json, sys; print(json.load(sys.stdin)["id"])')
curl -fsS -F 'file=@input.docx' "$BASE/sessions/$SESSION_ID/upload"
ARTIFACT_ID=$(curl -fsS -H 'Content-Type: application/json' \
  -d '{"content":"Set the first paragraph to Updated first paragraph"}' \
  "$BASE/sessions/$SESSION_ID/messages" |
  python -c 'import json, sys; print(json.load(sys.stdin)["artifact_id"])')
curl -fsS "$BASE/artifacts/$ARTIFACT_ID/download" -o document-v1.docx
```

Send another message to the same session to edit its latest version. Earlier artifact IDs still download their saved versions. To supply an image, post it to the same upload endpoint with `-F kind=image`; the returned `file_id` is the image reference for the plan. Interactive endpoint documentation is at `/docs`.
