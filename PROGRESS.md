# Progress

| Phase | Status | Test result | Known issues |
| --- | --- | --- | --- |
| 1. Skeleton and config | Complete | `python -m pytest -q`: 1 passed | None |
| 2. Schemas and DOCX analyzer | Complete | `python -m pytest -q`: 6 passed, including real PDF conversion | Page matching is approximate. Unmatched content, image-only items, and failed or unavailable renders can leave page numbers null. |
| 2b. Analyzer upgrades | Complete | `python -m pytest -q`: 9 passed | Effective font names describe one representative typeface per run. Word may choose different fonts for different scripts. |
| 3. DOCX applier | Complete | `python -m pytest -q`: 24 passed | A table row with vertically merged cells cannot be used as the template for a new row. |
| 4. DOCX validators | Complete | `python -m pytest -q`: 30 passed | Output validation compares the saved Word XML against the planned result. Re-saving in another editor can change the XML and trigger differences. Windows execution was not available for this run. |
| 5. LangGraph workflow | Complete | `python -m pytest -q`: 34 passed | OpenAI requires an explicit provider and key. The live service was not called in the tests. |
| 6. RAG and citations | Complete | `python -m pytest -q`: 37 passed | Tests use local retrieval and fake search. Pinecone and Tavily require configuration and were not called live. |
| 7. API and database | Complete | `python -m pytest -q`: 41 passed | API tests use SQLite. The PostgreSQL driver was initialized without a live server. New direct dependencies have Windows x64 wheels for Python 3.11 to 3.13. Runtime tests ran on Linux with Python 3.12. |

## DOCX usability follow-up

| Phase | Status | Verification |
| --- | --- | --- |
| 1. React workspace | Complete | UI session, upload, edit, citation and download tests; keyless API creates two versions. |
| 2. Conversation | Complete | Tests cover scoped history, clipping, failed turns, new uploads, and a concurrent conflict. |
| 3. Research | Complete | Tests cover retrieval with injected embeddings, source errors, invented IDs, and versioned citations. Live providers were not called. |
| 4. Deployment and security | Complete | Tests cover owner isolation, CORS/origin checks, and fixed-length and streamed request limits. Windows runtime and a live PostgreSQL server were not tested. |

Final verification on Linux: 51 pytest tests passed, 2 frontend tests passed, the TypeScript/Vite build passed, and a production HTTP smoke test served the UI and downloaded both DOCX versions.

## DOCX formatting milestones

Milestone 1 adds direct font size, RGB color, bold, and italic for explicit body paragraphs, unique exact passages, and selected built-in Word heading levels. The API reports changed paragraph IDs. Paragraph layout, section layout, table formatting, and image formatting milestones remain pending.

Verification: 68 backend tests passed, 2 frontend tests passed, and the production build succeeded. Rendered positioning was not tested.
