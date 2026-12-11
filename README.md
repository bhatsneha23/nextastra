# Nextastra Document Studio

Nextastra Document Studio currently has two work modes:

- **DOCX**: upload a Word document, use chat-style local commands or a configured model, and download saved versions. The uploaded source stays unchanged.
- **PPTX**: upload and inspect a PowerPoint, then use explicit local commands to edit slide text, text formatting, or delete a slide. Each edit returns a downloadable copy.

The DOCX workflow stores sessions and versions in the configured database. PPTX uploads and edits are currently held in the browser page and are not restored after a reload or session switch. PPTX commands are exact commands, not open-ended natural-language requests.

## What works today

| Mode | Implemented | Not implemented in this version |
| --- | --- | --- |
| DOCX | Paragraph text edits, unique phrase replacement, supported run formatting, uploads, chat history, and versioned downloads. | Arbitrary formatting/layout operations such as margins, borders, and full-page layout editing. |
| PPTX | Slide/title/shape/text analysis; direct text-formatting summaries; text replacement in a text shape; font, size, text color, bold, italic; delete a slide while retaining at least one slide. | Page-layout or slide-master editing, chart/animation editing, and persistent PPTX versions. |

PPTX output is round-tripped through `python-pptx`; check edited files in PowerPoint, especially if they contain complex or unsupported elements.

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

## Usage guidelines

1. Open the Vite URL and choose **DOCX** or **PPTX** in the left-side work-mode switch.
2. Create or select a session. Upload the matching `.docx` or `.pptx` file and wait for its analysis to appear.
3. Use the paragraph IDs shown in DOCX mode or the slide and shape IDs shown in PPTX mode. IDs must match the uploaded document.
4. Enter **one supported command per message** in the mode's instruction bar. In formatting commands, write options as `name=value` without spaces around `=`.
5. Download the generated file from the assistant reply (DOCX) or PPTX edit panel. DOCX versions are saved to the session; PPTX uploads and edits remain in the current browser page and are lost after a reload or session switch.

Examples:

- DOCX: `Set p_2 to Revised paragraph text`
- DOCX formatting: `Format p_1 size=17 bold=true`
- PPTX: `Format title slide 2 size=30 color=#1F4E79 bold=true`

In the default keyless mode, use the exact command forms documented below; arbitrary natural-language editing requests are not supported. See [DOCX text and heading formatting](#docx-text-and-heading-formatting) and [PPTX analysis and basic edits](#pptx-analysis-and-basic-edits) for all supported commands and limitations.

## Try two edits without API keys

From the repository root, run `python scripts/generate_demo.py` to generate a synthetic template and two sample outputs in `samples/generated/`. These files are ignored by Git.

1. Create a session and upload `samples/generated/template.docx`.
2. Send `Set p_2 to First draft`. Download version 1 from the assistant reply.
3. Send `Replace "draft" with "edition"`. Download version 2. Version 1 remains downloadable, and the uploaded source stays byte-for-byte unchanged.

The session shows body paragraph IDs with short previews. **Use ID** starts a `Set p_N to` instruction for that paragraph. Local mode also understands the examples below. When an instruction names a paragraph ID, the planner's compact view includes up to 12,000 combined characters of explicitly targeted text. Image uploads accept PNG and JPEG and provide a session-scoped file ID for model or scripted plans.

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
| `LLM_PROVIDER` | `fake` uses the keyless local command planner. `openai` and `gemini` use their configured model providers for DOCX planning. |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | OpenAI provider settings. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini provider settings. |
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

## DOCX text and heading formatting

With the keyless local planner, DOCX chat accepts the following exact command forms. DOCX `size` values use half-point increments; colors are six-digit RGB; `bold` and `italic` accept `true` or `false`.

- `Set p_2 to Revised paragraph text` replaces the paragraph's text.
- `Replace "draft" with "final" in p_2` replaces the exact, case-sensitive phrase in that paragraph. The `in p_N` part may be omitted only if exactly one paragraph matches.

- `Format p_5 size=14 bold=false` applies formatting to all text runs in one body paragraph.
- `Format p_5 text "unique phrase" italic=true color=#254678` applies formatting to one exact, case-sensitive text match in that paragraph.
- `Format headings 1,2 size=18` formats paragraphs using the selected built-in Word heading styles.
- `Format all headings bold=true` formats the built-in heading levels present in the document.

Supported DOCX formatting properties are `size`, `color`, `bold`, and `italic`. Use `python scripts/analyze.py input.docx --compact` to find paragraph IDs and heading levels. Configuring OpenAI or Gemini enables model-driven DOCX planning within the existing editing capabilities.

Heading commands apply formatting to runs. Shared style definitions, derived custom styles, and unselected heading levels stay in place. The saved DOCX is reopened and structurally validated. Size and emphasis changes can reflow text, and rendered positions are not verified.

## Offline natural-language editing

Use `LLM_PROVIDER=fake` and leave `FAKE_EDIT_PLAN` unset. The offline interpreter uses built-in rules and requires no keys, network services, or model files. This mode skips research and does not offer an optional local model.

| Instruction | Scope |
| --- | --- |
| Change the size of all text to 23. | Nonempty body paragraphs. Tables, headers, footers, and text boxes are excluded. |
| Make the third heading 14 points. | Third nonempty built-in Word heading in document order, across heading levels. |
| Change red to yellow in the footer of every page. | Matching red runs across distinct stored footer stories, including linked stories once. This does not locate rendered pages. |
| Replace ‘draft’ with ‘final’ and make the title bold. | A unique exact match in a body paragraph, then the unique nonempty built-in Word Title paragraph. |
| Make the title 20 points and turn the footer text yellow. | The unique Title and a single footer story. If there are several, say “every footer” or use a footer paragraph ID. |

Use straight or curly quotes for exact, case-sensitive replacement text. Join independent edits with “and”, “then”, or a semicolon. Existing explicit ID commands still work. Named colors use fixed RGB values, such as red `#FF0000` and yellow `#FFFF00`. You can supply exact hex values for other shades. Source-color edits compare the analyzer’s effective run color, including resolvable style and theme colors.

The interpreter asks for clarification when the language or target falls outside the supported patterns. It refuses conflicting edits, missing matches, fields and unsupported wrapped content. A failure in any instruction prevents a new artifact. Body text replacement, size, color, bold and italic are the offline surface here. Layout changes, table formatting, text-box edits, and rendered page or coordinate targeting are outside it.

For a repeatable benchmark, keep a held-out set of real user phrasing, accepted paraphrases, compound requests with quoted punctuation, unsupported requests and ambiguous documents. Label each with expected ordered actions, exact values, target IDs or an expected clarification. Measure exact-plan matches, correct clarifications, and unintended artifact creation separately. Reopen saved documents to check formatting and original-file integrity. No aggregate accuracy claim is made without that evaluation.

## PPTX analysis and basic edits

Choose **DOCX** or **PPTX** in the left-side work-mode switch. In PPTX mode, click **Upload PPTX**. The report shows slide numbers and title placeholders, top-level shape IDs, names, types, text previews, and distinct direct run-formatting values when present. Shape IDs are scoped to their slide. Unset formatting can be inherited from a theme or layout.

The bottom PPTX instruction bar accepts one exact command per edit:

- `Delete slide 3` deletes slide 3. Slide numbering starts at 1, invalid numbers are rejected, and the last remaining slide cannot be deleted.
- `Set slide 1 shape 3 to Updated title` replaces all text in that text-box or placeholder shape.
- `Format title slide 1 size=28 color=#254678 bold=true` formats the title placeholder on slide 1.
- `Format slide 1 shape 4 font="Aptos Display" size=18 italic=true` formats the text in a selected shape. For font names containing spaces, use quotes.

PPTX formatting options are `font`, `size` (1–400 points), `color` (six-digit RGB), `bold`, and `italic`. A successful edit updates the in-page preview and returns a downloadable `.pptx`; edits in the same page use the latest result as their input. The original upload is not modified. PPTX files and edits are not saved to the database and are lost from the current page after a reload or session switch.

PPTX text replacement currently supports text-box and placeholder shapes. Formatting supports text runs in text shapes and table shapes; it does not edit table cell text. Replacing all text in a shape may reset that shape's direct run formatting, so apply a `Format` command afterward if needed. Page layouts, slide masters, charts, animations, and image editing are not implemented. Inspect generated files in PowerPoint, since round-tripping may affect unsupported presentation features.
