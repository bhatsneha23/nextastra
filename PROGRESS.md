# Progress

| Phase | Status | Test result | Known issues |
| --- | --- | --- | --- |
| 1. Skeleton and config | Complete | `python -m pytest -q`: 1 passed | None |
| 2. Schemas and DOCX analyzer | Complete | `python -m pytest -q`: 6 passed, including real PDF conversion | Page matching is approximate. Unmatched content, image-only items, and failed or unavailable renders can leave page numbers null. |
| 2b. Analyzer upgrades | Complete | `python -m pytest -q`: 9 passed | Effective font names describe one representative typeface per run. Word may choose different fonts for different scripts. |
| 3. DOCX applier | Complete | `python -m pytest -q`: 24 passed | A table row with vertically merged cells cannot be used as the template for a new row. |
