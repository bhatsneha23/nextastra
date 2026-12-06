import argparse
import json
import sys
from pathlib import Path

# Support running this file directly from any working directory.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.analyzers.compact import to_compact
from backend.app.handlers.base import InvalidDocxError, UnsupportedDocumentError
from backend.app.handlers.registry import get_handler


def main() -> None:
    """Print the blueprint for a DOCX file as JSON."""
    parser = argparse.ArgumentParser(description="Print a DOCX blueprint as JSON.")
    parser.add_argument("path", type=Path)
    parser.add_argument("-o", "--output", type=Path, help="Write UTF-8 JSON to this file.")
    parser.add_argument("--compact", action="store_true", help="Show the compact body view.")
    args = parser.parse_args()
    try:
        blueprint, _ = get_handler(args.path).analyze(args.path)
    except (InvalidDocxError, UnsupportedDocumentError) as exc:
        parser.exit(1, f"{exc}\n")
    data = to_compact(blueprint) if args.compact else blueprint.model_dump(mode="json")
    if args.output:
        if args.output.resolve() == args.path.resolve() or (
            args.output.exists() and args.output.samefile(args.path)
        ):
            parser.exit(1, "The output path must differ from the input DOCX.\n")
        try:
            args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            parser.exit(1, f"Could not write JSON: {exc}\n")
    else:
        # ASCII JSON escapes keep redirected Windows stdout safe on every code page.
        print(json.dumps(data, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
