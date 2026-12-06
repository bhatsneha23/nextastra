import struct
import subprocess
import sys
import zlib
from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches

from backend.app.appliers.docx_applier import apply_edits
from backend.app.appliers.errors import (
    DocxEditError, FieldOverwriteError, InvalidImageError, InvalidTargetError,
    TableIndexError, UnknownTargetError,
)
from backend.app.schemas.edit_plan import EditPlan
from backend.app.validators.docx_output import validate_output


def _png(path: Path, width: int, height: int) -> Path:
    """Write a small, valid RGB PNG without a separate image dependency."""
    def chunk(name: bytes, data: bytes) -> bytes:
        """Encode a PNG chunk and its checksum."""
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    pixels = (b"\0" + b"\x8f\x00\x00" * width) * height
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")
    )
    return path


@pytest.fixture
def editable_docx(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Generate an input with mixed runs, a formatted table, and two pictures."""
    source = tmp_path / "input.docx"
    original_image = _png(tmp_path / "original.png", 2, 2)
    replacement = _png(tmp_path / "replacement.png", 4, 2)
    document = Document()
    document.sections[0].left_margin = Inches(1.37)
    header = document.sections[0].header.paragraphs[0]
    header.add_run("Header").italic = True
    footer = document.sections[0].footer.paragraphs[0]
    footer.add_run("Footer").bold = True
    document.add_paragraph("Unrelated")
    mixed = document.add_paragraph(style="Heading 2")
    mixed.add_run("A ty").bold = True
    mixed.add_run("po stays").italic = True
    document.add_paragraph().add_run().add_picture(str(original_image), width=Inches(1))
    document.add_paragraph("Also unrelated").add_run().add_picture(str(original_image), width=Inches(1))
    table = document.add_table(rows=1, cols=2, style="Table Grid")
    table.cell(0, 0).paragraphs[0].add_run("Alpha").bold = True
    table.cell(0, 1).paragraphs[0].add_run("Beta").italic = True
    document.add_paragraph("After table")
    document.save(source)
    return source, original_image, replacement


def _plan(*actions: dict[str, object], allow_fields: bool = False) -> EditPlan:
    """Build a validated edit plan from fixture instructions."""
    return EditPlan.model_validate({"actions": actions, "allow_field_overwrite": allow_fields})


@pytest.mark.parametrize("action", [
    "set_text", "replace_text", "replace_with_image", "replace_image", "insert_paragraph_after",
    "delete_element", "set_table_cell", "add_table_row", "set_header_text", "set_footer_text",
])
def test_each_action(
    action: str, editable_docx: tuple[Path, Path, Path], tmp_path: Path,
) -> None:
    """Reopen the edited DOCX and verify each action and unrelated content."""
    source, original, replacement = editable_docx
    payloads = {
        "set_text": {"element_id": "p_2", "text": "Café"},
        "replace_text": {"element_id": "p_2", "find": "typo", "replace": "fix"},
        "replace_with_image": {"element_id": "p_2", "image_path": str(replacement), "width_inches": 2},
        "replace_image": {"element_id": "img_1", "image_path": str(replacement), "keep_aspect_ratio": True},
        "insert_paragraph_after": {"element_id": "p_2", "text": "Inserted"},
        "delete_element": {"element_id": "img_1"},
        "set_table_cell": {"element_id": "t_1", "row": 0, "col": 0, "text": "Updated"},
        "add_table_row": {"element_id": "t_1", "cells": ["Gamma", "Delta"]},
        "set_header_text": {"element_id": "hdr_1", "text": "New header"},
        "set_footer_text": {"element_id": "ftr_1", "text": "New footer"},
    }
    output = tmp_path / "output.docx"
    plan = _plan({"action": action, **payloads[action]})
    apply_edits(source, plan, output)
    assert validate_output(source, output, plan) == []
    result = Document(output)
    assert result.paragraphs[0].text == "Unrelated"
    assert result.paragraphs[-2].text == "Also unrelated"
    assert result.paragraphs[-1].text == "After table"
    assert result.sections[0].left_margin == Document(source).sections[0].left_margin
    header = result.sections[0].header.paragraphs[0]
    footer = result.sections[0].footer.paragraphs[0]
    assert header.text == ("New header" if action == "set_header_text" else "Header")
    assert footer.text == ("New footer" if action == "set_footer_text" else "Footer")
    assert header.runs[0].italic is True and footer.runs[0].bold is True
    paragraph = result.paragraphs[1]
    table = result.tables[0]
    if action == "set_text":
        assert paragraph.text == "Café" and len(paragraph.runs) == 1
        assert paragraph.runs[0].bold is True
    elif action == "replace_text":
        assert [run.text for run in paragraph.runs] == ["A fi", "x stays"]
        assert paragraph.runs[0].bold is True and paragraph.runs[1].italic is True
    elif action == "replace_with_image":
        assert paragraph.text == "" and paragraph.style.name == "Heading 2"
        assert result.inline_shapes[0].width == Inches(2)
    elif action == "replace_image":
        assert result.inline_shapes[0].width == Inches(1)
        assert result.inline_shapes[0].height == Inches(0.5)
        assert result.inline_shapes[1].height == Inches(1)
        with ZipFile(output) as package:
            pictures = [package.read(name) for name in package.namelist() if name.startswith("word/media/")]
        assert replacement.read_bytes() in pictures
        assert original.read_bytes() in pictures
    elif action == "insert_paragraph_after":
        inserted = result.paragraphs[2]
        assert inserted.text == "Inserted" and inserted.style.name == "Heading 2"
        assert inserted.runs[0].bold is True
    elif action == "delete_element":
        assert len(result.inline_shapes) == 1
        assert len(result.paragraphs) == 4
    elif action == "set_table_cell":
        cell = table.cell(0, 0).paragraphs[0]
        assert cell.text == "Updated" and cell.runs[0].bold is True
        assert table.cell(0, 1).text == "Beta"
    elif action == "add_table_row":
        assert table.rows[0].cells[0].text == "Alpha"
        assert [cell.text for cell in table.rows[1].cells] == ["Gamma", "Delta"]
        assert table.cell(1, 0).paragraphs[0].runs[0].bold is True
        assert table.cell(1, 1).paragraphs[0].runs[0].italic is True


def test_original_bytes_and_multiple_edits(
    editable_docx: tuple[Path, Path, Path], tmp_path: Path,
) -> None:
    """Delete and insert before editing a later ID in the same plan."""
    source, _, _ = editable_docx
    original = source.read_bytes()
    output = tmp_path / "output.docx"
    apply_edits(source, _plan(
        {"action": "delete_element", "element_id": "p_1"},
        {"action": "insert_paragraph_after", "element_id": "p_2", "text": "Inserted", "style": "Title"},
        {"action": "set_text", "element_id": "p_5", "text": "New ending"},
    ), output)
    result = Document(output)
    assert [p.text for p in result.paragraphs] == [
        "A typo stays", "Inserted", "", "Also unrelated", "New ending",
    ]
    assert result.paragraphs[1].style.name == "Title"
    assert source.read_bytes() == original


def test_footer_field_survives_body_and_opted_in_footer_edit(tmp_path: Path) -> None:
    """Keep the PAGE instruction and result in both permitted edit paths."""
    source, output = tmp_path / "input.docx", tmp_path / "output.docx"
    document = Document()
    document.add_paragraph("Body")
    footer = document.sections[0].footer.paragraphs[0]
    footer.text = "Page "
    field = parse_xml(f"""
        <w:fldSimple {nsdecls('w')} w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple>
    """)
    footer._element.append(field)
    document.save(source)
    action = {"action": "set_footer_text", "element_id": "ftr_1", "text": "P. "}
    with pytest.raises(FieldOverwriteError):
        apply_edits(source, _plan(action), output)
    for plan, expected in (
        (_plan({"action": "set_text", "element_id": "p_1", "text": "Body update"}), "Page "),
        (_plan(action, allow_fields=True), "P. "),
    ):
        apply_edits(source, plan, output)
        paragraph = Document(output).sections[0].footer.paragraphs[0]
        assert paragraph.text == expected
        result = paragraph._element.find(qn("w:fldSimple"))
        assert result.get(qn("w:instr")) == "PAGE"
        assert next(result.iter(qn("w:t"))).text == "1"


def test_failed_plan_does_not_publish_partial_output(
    editable_docx: tuple[Path, Path, Path], tmp_path: Path,
) -> None:
    """Report bad targets, images, or coordinates without changing output."""
    source, _, _ = editable_docx
    output = tmp_path / "output.docx"
    output.write_bytes(b"prior output")
    cases = [
        (UnknownTargetError, {"action": "set_text", "element_id": "p_99", "text": "x"}),
        (InvalidTargetError, {"action": "set_text", "element_id": "t_1", "text": "x"}),
        (InvalidImageError, {"action": "replace_image", "element_id": "img_1", "image_path": "missing.png"}),
        (InvalidImageError, {"action": "replace_image", "element_id": "img_1", "image_path": "image.gif"}),
        (TableIndexError, {"action": "set_table_cell", "element_id": "t_1", "row": 1, "col": 0, "text": "x"}),
        (TableIndexError, {"action": "add_table_row", "element_id": "t_1", "cells": ["x"]}),
        (InvalidTargetError, {"action": "replace_text", "element_id": "p_1", "find": "missing", "replace": "x"}),
    ]
    for error, action in cases:
        with pytest.raises(error):
            apply_edits(source, _plan({"action": "set_text", "element_id": "p_1", "text": "First"}, action), output)
        assert output.read_bytes() == b"prior output"
    with pytest.raises(DocxEditError, match="different file"):
        apply_edits(source, _plan(), source)


def test_read_only_shapes(tmp_path: Path) -> None:
    """Reject plans targeting floating drawings or text boxes."""
    source = tmp_path / "input.docx"
    document = Document()
    paragraph = document.add_paragraph()
    shape = paragraph.add_run().add_picture(str(_png(tmp_path / "image.png", 1, 1)))
    shape._inline.tag = qn("wp:anchor")
    box = OxmlElement("w:txbxContent")
    box.append(OxmlElement("w:p"))
    paragraph.add_run()._element.append(box)
    document.save(source)
    for identifier in ("img_1", "textbox_1"):
        with pytest.raises(InvalidTargetError, match="read-only"):
            apply_edits(source, _plan({"action": "delete_element", "element_id": identifier}), tmp_path / "out.docx")


def test_apply_cli(editable_docx: tuple[Path, Path, Path], tmp_path: Path) -> None:
    """Apply the checked-in example using the CLI and a distinct output path."""
    source, _, _ = editable_docx
    output = tmp_path / "output.docx"
    root = Path(__file__).resolve().parents[2]
    subprocess.run(
        [sys.executable, str(root / "scripts/apply.py"), str(source),
         str(root / "samples/example_edit_plan.json"), str(output)],
        cwd=tmp_path, check=True, capture_output=True, timeout=10,
    )
    assert Document(output).paragraphs[0].text == "Updated first paragraph"
