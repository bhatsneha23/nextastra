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
