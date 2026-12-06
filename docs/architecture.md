# Architecture

The React frontend uses the FastAPI session, upload, message, and artifact routes. The API owns document and image storage. A browser ownership credential scopes all access to sessions, files, conversation history, citations, and downloads. Images are addressed by an uploaded file ID within the selected session.

The workflow runs these steps in order.

1. The DOCX handler analyzes the current artifact or original. The session endpoint returns paragraph IDs and short previews to the UI so a user can target the correct paragraph. The planner receives the compact view, the current instruction, any research excerpts, and bounded conversation context. Explicitly named paragraph IDs expand their text in that compact view up to a combined 12,000-character budget; other text remains abbreviated. The full blueprint stays private to deterministic application code.
2. Request interpretation checks for a factual or sourcing request. Research ranks excerpts by similarity and labels each source. The keyless mode uses hashed vectors and a fake web search. Semantic embeddings and web search are explicit opt-ins.
3. The planner returns a typed edit plan. Application code validates targets, image references, citations, and editing rules. Invalid plans can be retried twice. Only trusted code applies and validates the edit on a separate copy.
4. The API publishes a version after validation and a session revision check. The previous version remains downloadable. A version stores citations for the markers its document still contains.

The planner receives up to six successful turns on the active uploaded source, in chronological order. History clips each prior request to 900 characters and each reply to 350. Failed turns remain visible in the conversation and do not enter planner history. Replacing the DOCX starts context for the new source while keeping earlier results available. Concurrent edits against the same revision can both plan, but only one can publish. The stale request gets HTTP 409 and can be retried against the new version.

DOCX is the only registered document format. The handler interface is the point of extension for later format work.

## Proposed format milestones

- **PPTX.** Analyze slide order, stable shape IDs, text runs, tables, and images behind a new handler. Start with text edits in named shapes on a copy. Validate slide order, edited text, slide layouts, and untouched media. Use synthetic decks with mixed formatting, duplicate shape names, tables, and images.
- **XLSX.** Analyze sheets, ranges, cell types, styles, formulas, and merged regions behind a separate handler. Start with value edits to explicitly named cells. Validate the workbook, changed cells, and preservation of formulas, styles, and merged ranges outside the edit. Use synthetic multi-sheet workbooks with formulas, styled cells, and merged regions.
