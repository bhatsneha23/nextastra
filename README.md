# Nextastra Document Studio

Edit DOCX files in a browser conversation. Nextastra keeps the uploaded original and saves each successful edit as a separate download. Local mode works without API keys.

## Setup

Use Python 3.11–3.13 and Node.js 22 or newer.

**Bash**

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn backend.app.main:app --port 8000
```

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn backend.app.main:app --port 8000
```

In a second terminal, run the frontend.

```sh
cd frontend
npm ci
npm run dev
```

Open the Vite URL, typically `http://localhost:5173`. It forwards `/api` to the backend. API docs are at `http://localhost:8000/docs`.

## Try two edits without API keys

From the repository root, run `python scripts/generate_demo.py` to generate a synthetic template and two sample outputs in `samples/generated/`. These files are ignored by Git.

1. Create a session and upload `samples/generated/template.docx`.
2. Send `Set p_2 to First draft`. Download version 1 from the assistant reply.
3. Send `Replace "draft" with "edition"`. Download version 2. Version 1 remains downloadable, and the uploaded source stays byte-for-byte unchanged.

The session shows body paragraph IDs with short previews; **Use ID** starts a `Set p_N to ` instruction for that paragraph. Local mode supports `Set p_N to text` and `Replace "old" with "new" in p_N`. Omit the paragraph ID for a replacement only when the compact view identifies one matching paragraph. When an instruction names a paragraph ID, the planner's compact view includes up to 12,000 combined characters of explicitly targeted text; other paragraph text remains shortened. The local planner returns a clear error for instructions outside the supported commands. For broader edits, configure OpenAI. Image uploads accept PNG and JPEG and provide a session-scoped file ID for model or scripted plans.

The same workflow is available with curl from Bash. Run commands from the repository root after starting the backend. The cookie jar holds the browser-equivalent ownership credential.

```sh
API=http://localhost:8000/api
JAR=$(mktemp)
SESSION=$(curl -fsS -c "$JAR" -X POST "$API/sessions" | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')
curl -fsS -b "$JAR" -F 'file=@samples/generated/template.docx' "$API/sessions/$SESSION/upload"
edit() {
  curl -fsS -b "$JAR" -H 'Content-Type: application/json' -d "$1" "$API/sessions/$SESSION/messages" |
    python -c 'import json,sys; print(json.load(sys.stdin)["artifact_id"])'
}
V1=$(edit '{"content":"Set p_2 to First draft"}')
curl -fsS -b "$JAR" "$API/artifacts/$V1/download" -o samples/generated/download-v1.docx
V2=$(edit '{"content":"Replace \"draft\" with \"edition\""}')
curl -fsS -b "$JAR" "$API/artifacts/$V2/download" -o samples/generated/download-v2.docx
```

Keep the cookie jar private. Delete it after the demo if you do not need to reopen that session.

## Configuration

Copy `.env.example` to `.env` if you want to change the defaults. Keep API keys in environment variables or a private `.env`.

| Setting | Default or purpose |
| --- | --- |
| `DATABASE_URL` | `sqlite:///./app.db`. Also accepts a PostgreSQL connection URL. |
| `STORAGE_DIR`, `MAX_UPLOAD_BYTES` | `uploads` and 10 MiB per file. Use persistent storage for deployments. |
| `LLM_PROVIDER`, `OPENAI_API_KEY`, `OPENAI_MODEL` | Keyless local editing by default. Set `LLM_PROVIDER=openai` and a key for model-driven editing. |
| `FAKE_EDIT_PLAN` | Optional scripted JSON plan for a keyless test or demo. |
| `EMBEDDING_PROVIDER`, `OPENAI_EMBEDDING_MODEL` | Local hashed vectors by default. Set `EMBEDDING_PROVIDER=openai` and a key for semantic retrieval with 512-dimensional vectors. |
| `TAVILY_API_KEY` | Opt into web search. The default fake performs no web requests. |
| `PINECONE_INDEX_HOST`, `PINECONE_API_KEY` | Opt into a Pinecone index configured for 512 dimensions and cosine distance. Use a dedicated index. |
| `FRONTEND_DIR` | Optional production frontend directory, typically `frontend/dist`. |
| `SECURE_COOKIES`, `CORS_ORIGINS` | Set secure cookies for HTTPS. Keep CORS off for same-origin use or provide a JSON list of exact trusted origins. |

## CLI and tests

```sh
python scripts/analyze.py samples/generated/template.docx --compact
python scripts/apply.py samples/generated/template.docx samples/example_edit_plan.json samples/generated/cli-output.docx
python -m pytest -q
cd frontend
npm test
npm run build
```

The analyzer can use LibreOffice for approximate page estimates when available. Image widths in edit plans use inches. To edit a header or footer paragraph containing a field, `allow_field_overwrite` must be explicitly enabled. The edit preserves the field.

See [Architecture](docs/architecture.md) for the workflow and conversation rules and [Deployment](docs/deployment.md) for ownership, retention, and hosting.

## Text and heading formatting

Local commands accept `size` in half-point increments, `color` as six-digit RGB, and `bold` and `italic` as `true` or `false`. Omitted properties keep their existing values.

- `Format p_5 size=14 bold=false` applies to the text runs of one body paragraph.
- `Format p_5 text "unique phrase" italic=true color=#254678` applies to one exact, case-sensitive match in that paragraph, including matches across plain runs.
- `Format headings 1,2 size=18` applies to body paragraphs with the selected built-in Word styles. `Format all headings bold=true` selects every built-in Heading 1 through Heading 9 level used by a nonempty body paragraph in the document.

Use `python scripts/analyze.py input.docx --compact` to locate paragraph IDs and heading levels. The `set_text_format` plan action takes a `paragraph` target with an `element_id` and optional `text`, or a `heading_styles` target with explicit `levels`. The assistant reply and API `formatted_element_ids` identify the paragraphs whose direct formatting changed.

Heading commands apply direct run formatting. Shared style definitions, derived custom styles, and unselected heading levels stay in place. Formatting targets are limited to body paragraphs. Headers, footers, tables, text boxes, fields, wrapped content, page-based selections, and splitting runs with non-text content are outside this operation. The command returns an error when a selection cannot be resolved safely. The saved DOCX is reopened and structurally validated. Size and emphasis changes can reflow text, and rendered positions are not verified. Arbitrary natural-language interpretation requires a configured model.
<<<<<<< HEAD

## PPTX analysis and basic edits

Choose **DOCX** or **PPTX** in the left-side work-mode switch. The PPTX mode has a separate upload flow and bottom edit-instructions bar. Upload a `.pptx` to inspect slide numbers and titles, plus each shape's ID, name, type, text preview, and direct run formatting. The command field supports these keyless local edits:

- `Delete slide 3` (the presentation must retain at least one slide)
- `Set slide 1 shape 3 to Updated title`
- `Format title slide 1 size=28 color=#254678 bold=true`
- `Format slide 1 shape 4 font="Aptos Display" size=18 italic=true`

Formatting options are `font`, `size` (points), `color` (six-digit RGB), `bold`, and `italic`. Analysis shows direct run formatting when present; unset values can come from the theme or layout. Shape IDs are shown in the analysis and are scoped to each slide. Each edit returns a downloadable `.pptx`; subsequent edits in the current page build on the latest result. Files and analysis are not persisted after reloading or switching sessions. Replacing all text in a shape may reset its direct run formatting; apply a `Format` command afterward if needed. This proof of concept does not edit page layouts, slide masters, charts, or animations. Complex presentations should be checked for unsupported PowerPoint content after round-tripping. Install updated dependencies with `python -m pip install -r requirements.txt`.
=======
>>>>>>> origin/main
