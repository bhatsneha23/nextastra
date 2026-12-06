from pathlib import Path

from backend.app.analyzers.docx import analyze_docx
from backend.app.appliers.docx_applier import apply_edits
from backend.app.handlers.base import DocumentHandler, ElementMap
from backend.app.schemas.blueprint import Blueprint
from backend.app.schemas.edit_plan import EditPlan


class DocxHandler(DocumentHandler):
    """Handle the DOCX format."""

    def analyze(self, path: str | Path) -> tuple[Blueprint, ElementMap]:
        """Inspect a Word document."""
        return analyze_docx(path)

    def apply_edits(self, source: Path, output: Path, plan: EditPlan) -> None:
        """Apply an edit plan and write a distinct DOCX file."""
        apply_edits(source, plan, output)

    def validate_output(self, path: Path) -> None:
        """Reserve the entry point for validating edited output."""
        raise NotImplementedError("DOCX output validation is not implemented")
