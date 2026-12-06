import argparse
import sys
from pathlib import Path

# Support running this file directly from any working directory.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.handlers.base import InvalidDocxError, UnsupportedDocumentError
from backend.app.handlers.registry import get_handler


def main() -> None:
    """Print the blueprint for a DOCX file as JSON."""
    parser = argparse.ArgumentParser(description="Print a DOCX blueprint as JSON.")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        blueprint, _ = get_handler(args.path).analyze(args.path)
    except (InvalidDocxError, UnsupportedDocumentError) as exc:
        parser.exit(1, f"{exc}\n")
    print(blueprint.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
