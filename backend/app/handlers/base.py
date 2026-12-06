from abc import ABC, abstractmethod
from pathlib import Path

from lxml.etree import _Element

from backend.app.schemas.blueprint import Blueprint
from backend.app.schemas.edit_plan import EditPlan

ElementMap = dict[str, _Element]


class InvalidDocxError(ValueError):
    """The input could not be read as a DOCX document."""


class UnsupportedDocumentError(ValueError):
    """No handler is registered for the requested extension."""


class DocumentHandler(ABC):
    """Interface for inspecting, editing and validating a document format."""

    @abstractmethod
    def analyze(self, path: str | Path) -> tuple[Blueprint, ElementMap]:
        """Inspect a document and return its blueprint and internal element map."""
        raise NotImplementedError

    @abstractmethod
    def apply_edits(self, source: Path, output: Path, plan: EditPlan) -> list[str]:
        """Apply a plan to a copy at the output path."""
        raise NotImplementedError

    @abstractmethod
    def validate_edit_plan(self, blueprint: Blueprint, plan: EditPlan) -> list[str]:
        """Find issues in an edit plan for the supplied blueprint."""
        raise NotImplementedError

    @abstractmethod
    def validate_output(self, original_path: Path, output_path: Path, plan: EditPlan) -> list[str]:
        """Find issues in the generated output for this plan."""
        raise NotImplementedError
