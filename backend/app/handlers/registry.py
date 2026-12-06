from pathlib import Path

from backend.app.handlers.base import DocumentHandler, UnsupportedDocumentError
from backend.app.handlers.docx import DocxHandler

HANDLERS: dict[str, DocumentHandler] = {".docx": DocxHandler()}


def get_handler(path: str | Path) -> DocumentHandler:
    """Find the handler for a file extension."""
    extension = Path(path).suffix.lower()
    try:
        return HANDLERS[extension]
    except KeyError as exc:
        raise UnsupportedDocumentError(f"Unsupported document extension: {extension!r}") from exc
