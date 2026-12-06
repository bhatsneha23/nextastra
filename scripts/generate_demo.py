import argparse
import sys
from pathlib import Path

from docx import Document

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.handlers.registry import get_handler
from backend.app.schemas.edit_plan import EditPlan, ReplaceText, SetText


def generate(directory: Path) -> None:
    """Generate a synthetic Word template and two independently saved edits."""
    directory.mkdir(parents=True, exist_ok=True)
    original, first, second = (
        directory / name for name in ("template.docx", "example-v1.docx", "example-v2.docx")
    )
    if any(path.exists() for path in (original, first, second)):
        raise FileExistsError("Demo files already exist. Choose a new output directory.")
    document = Document()
    document.add_heading("Project update", level=1)
    document.add_paragraph("Original project notes.")
    document.sections[0].header.paragraphs[0].text = "Nextastra sample"
    document.sections[0].footer.paragraphs[0].text = "Synthetic template"
    table = document.add_table(rows=2, cols=2, style="Table Grid")
    for row, entries in zip(table.rows, [("Item", "Status"), ("Draft", "In progress")]):
        for cell, text in zip(row.cells, entries):
            cell.text = text
    document.save(original)
    handler = get_handler(original)
    handler.apply_edits(original, first, EditPlan(actions=[
        SetText(action="set_text", element_id="p_2", text="First draft"),
    ]))
    handler.apply_edits(first, second, EditPlan(actions=[
        ReplaceText(action="replace_text", element_id="p_2", find="draft", replace="edition"),
    ]))


def main() -> None:
    """Write demo files into a generated-output directory."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--output", type=Path, default=Path("samples/generated"))
    args = parser.parse_args()
    try:
        generate(args.output)
    except FileExistsError as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Wrote sample DOCX files to {args.output}")


if __name__ == "__main__":
    main()
