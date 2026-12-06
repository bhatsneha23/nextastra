Read AGENTS.md, PROGRESS.md, README.md and the existing code first (backend/app/handlers, analyzers, appliers, validators, schemas, scripts). Use the real function and class names you find there; do not rename them. Continue the DOCX editing POC. Do ONLY Phase 5, Phase 6 and Phase 7 now. Do not start the frontend.

## Git rules
- Work directly on `main`. No branches or pull requests.
- After each phase passes its tests, commit with a clear message and push to origin main.
- Never commit secrets, .env, .venv, uploads, generated files, or databases.
- If you cannot push to main, stop and tell me why.

## Reliability rules
1. After EACH phase run `python -m pytest -q`, fix every failure, then commit and push. Never move on with failing tests.
2. Update PROGRESS.md after each phase.
3. Must work on Windows with Python 3.11 to 3.13. New dependencies must have prebuilt Windows wheels. Pin versions you actually installed and tested. Use UTF-8 for all file reads and writes.
4. Everything must run and all tests must pass WITHOUT any API keys: use a FakeLLM by default, SQLite by default, in-memory vector store and a fake web search.
5. Simple code, type hints, short docstrings, no bare except, clear custom exceptions. Do not break existing tests.
6. If something cannot be made to work, record it under Known issues; do not fake it.

## Core rules
- The LLM NEVER edits files. It returns only an EditPlan (the existing Pydantic schema). Existing code validates and applies it to a copy of the original.
- The LLM sees only the compact view (to_compact), never the full blueprint.
- Never modify uploaded files. Every result is a new file, saved as a new version.

## Phase 5 - LangGraph workflow (backend/app/agents/)
Pin a LangGraph version you have tested.
State: file path, user request, blueprint, compact view, edit plan, errors, retry count, output path, citations.
Nodes: analyze -> research (optional, only if the request asks for facts or sources) -> plan_edits -> validate_plan -> apply -> validate_output.
- plan_edits calls an LLM through a small interface (LLMClient) that must return a valid EditPlan (structured output, validated with Pydantic). Provide FakeLLM (scripted plans, default) and one real provider chosen by environment variable (OpenAI or Anthropic via LangChain), disabled unless a key is set.
- If validate_plan fails or the LLM returns invalid JSON, go back to plan_edits with the error messages in the prompt, up to 2 retries, then return a clear error.
- If validate_output fails, return the errors and do not mark the result as successful.
- Write the system prompt for plan_edits clearly: allowed actions, how to refer to element ids, one example plan, and the rule "only change what the user asked for".
Tests: full graph with FakeLLM end to end on a generated .docx; a retry case; a failure case (bad target id every time); confirm the original file is untouched.

## Phase 6 - RAG and citations (backend/app/rag/)
- Interfaces VectorStore and WebSearch. Implementations: in-memory store (default) and Pinecone (enabled only by env vars); fake web search (default) and Tavily (enabled only by env var).
- Chunk the document text of the uploaded file and any research text. Each chunk keeps its source (filename and element id, or URL and title).
- When the request needs facts, the research node retrieves chunks, and the plan_edits prompt includes them with source ids. Generated text must carry citation ids; return them with the result, and optionally add a "Sources" paragraph at the end of the edited document when the user asks.
Tests use only the fakes.

## Phase 7 - API and database
- SQLAlchemy models: sessions, messages, files, artifacts (with version number), citations. SQLite by default, PostgreSQL through DATABASE_URL. Add Alembic or a simple create-all on startup, and explain which in the README.
- Endpoints: POST /sessions, GET /sessions, GET /sessions/{id}/messages, POST /sessions/{id}/upload, POST /sessions/{id}/messages (runs the graph, returns the assistant reply, artifact id, version number, citations, and any errors), GET /artifacts/{id}/download.
- Follow-up requests edit the latest artifact version and save a new version (v2, v3...), keeping the earlier ones.
- Secure uploads: only .docx; verify it is a valid zip with word/document.xml; maximum size from config; random stored filenames in a dedicated directory; prevent path traversal; images for edits go through the same checks (png/jpg only).
- Proper HTTP errors (400, 404, 413, 422) with readable messages.
Tests with FastAPI TestClient and FakeLLM: upload, send a message, download the result, send a second message and confirm version 2 exists and version 1 is unchanged, and the bad upload cases.

## When done
1. Show the pytest output.
2. Show `git log --oneline` confirming the commits are on main.
3. Update PROGRESS.md and README.md with the new commands and a curl or PowerShell example of the full upload -> message -> download flow.
4. Explain in simple language how the graph, the RAG part and the API work, and which files I should read first.