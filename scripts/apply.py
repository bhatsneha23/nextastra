import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.appliers.errors import DocxEditError
from backend.app.handlers.base import InvalidDocxError, UnsupportedDocumentError
from backend.app.handlers.registry import get_handler
from backend.app.schemas.edit_plan import EditPlan


def main() -> None:
    """Apply a UTF-8 JSON edit plan to a separate DOCX output file."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        plan = EditPlan.model_validate_json(args.plan.read_text(encoding="utf-8-sig"))
        get_handler(args.input).apply_edits(args.input, args.output, plan)
    except (OSError, UnicodeError, ValidationError, DocxEditError,
            UnsupportedDocumentError, InvalidDocxError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
