from pathlib import Path

from backend.app.analyzers.docx import analyze_docx
from backend.app.appliers.docx_applier import apply_edits
from backend.app.handlers.base import DocumentHandler, ElementMap
from backend.app.schemas.blueprint import Blueprint
from backend.app.schemas.edit_plan import EditPlan
from backend.app.validators.docx_output import compare_output, validate_output
from backend.app.validators.edit_plan import validate_edit_plan


class DocxHandler(DocumentHandler):
    """Handle the DOCX format."""

    def analyze(self, path: str | Path) -> tuple[Blueprint, ElementMap]:
        """Inspect a Word document."""
        return analyze_docx(path)

    def apply_edits(self, source: Path, output: Path, plan: EditPlan) -> list[str]:
        """Apply an edit plan and write a distinct DOCX file."""
        return apply_edits(source, plan, output, check_plan=self.validate_edit_plan, check_output=compare_output)

    def validate_edit_plan(self, blueprint: Blueprint, plan: EditPlan) -> list[str]:
        """Find issues before applying a DOCX edit plan."""
        return validate_edit_plan(blueprint, plan)

    def validate_output(self, original_path: Path, output_path: Path, plan: EditPlan) -> list[str]:
        """Find mismatches between a planned edit and the output DOCX."""
        return validate_output(original_path, output_path, plan)
