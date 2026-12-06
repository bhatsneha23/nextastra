import base64
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from lxml import etree
from pydantic import ValidationError

from backend.app.analyzers import pages
from backend.app.analyzers.docx import analyze_docx
from backend.app.handlers.base import InvalidDocxError, UnsupportedDocumentError
from backend.app.handlers.registry import get_handler
from backend.app.schemas.edit_plan import EditPlan

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jNXYAAAAASUVORK5CYII="
)


def test_blueprint_and_live_element_map(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Inspect a generated DOCX with interleaved content and linked sections."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    image_path = tmp_path / "pixel.png"
    image_path.write_bytes(PNG)
    source = tmp_path / "mixed.DOCX"
    document = Document()
    style = document.styles.add_style("Sample Body", WD_STYLE_TYPE.PARAGRAPH)
    style.font.name = "Calibri"
    style.font.size = Pt(14)
    document.styles.add_style("Unused", WD_STYLE_TYPE.PARAGRAPH)
    paragraph = document.add_paragraph(style=style)
    run = paragraph.add_run("Before table")
    run.bold = True
    run.italic = False
    run.font.color.rgb = RGBColor.from_string("123456")
    table = document.add_table(rows=1, cols=2, style="Table Grid")
    table.cell(0, 0).text = "Left"
    table.cell(0, 1).text = "Right"
    picture = document.add_paragraph("After table")
    picture.add_run().add_picture(str(image_path), width=Inches(1))
    floating = picture.add_run().add_picture(str(image_path), width=Inches(2))
    floating._inline.tag = qn("wp:anchor")
    header = document.sections[0].header.paragraphs[0]
    header.text = "Header"
    header.add_run().add_picture(str(image_path), width=Inches(1))
    document.sections[0].footer.paragraphs[0].text = "Footer"
    second = document.add_section()
    second.orientation = WD_ORIENT.LANDSCAPE
    second.page_width = Inches(11)
    second.page_height = Inches(8.5)
    second.left_margin = Inches(1)
    second.even_page_footer.paragraphs[0].text = "Even footer"
    document.save(source)
    before = hashlib.sha256(source.read_bytes()).digest()

    blueprint, id_map = get_handler(source).analyze(source)

    first, table_info, third, inline, anchor, empty = blueprint.elements
    assert [element.id for element in blueprint.elements] == [
        "p_1", "t_1", "p_2", "img_1", "img_2", "p_3"
    ]
    assert (first.text, first.style) == ("Before table", style.style_id)
    assert first.runs[0].bold is True
    assert first.runs[0].italic is False
    assert first.runs[0].color == "#123456"
    styles = {item.name: item for item in blueprint.styles}
    assert styles["Sample Body"].font == "Calibri"
    assert styles["Sample Body"].size_pt == 14
    assert "Unused" not in styles
    assert (table_info.rows, table_info.cols, table_info.style) == (1, 2, "TableGrid")
    assert table_info.cell_text == [["Left", "Right"]]
    assert third.text == "After table"
    assert (inline.placement, anchor.placement) == ("inline", "floating")
    assert inline.width_emu == Inches(1)
    assert anchor.height_emu == Inches(2)
    assert empty.text == ""
    assert all(element.approx_page is None for element in blueprint.elements)
    first_section, second_section = blueprint.sections
    assert first_section.headers["default"].text == "Header"
    assert second_section.headers["default"].linked_to_previous
    assert second_section.headers["default"].images[0].id == "img_3"
    assert first_section.footers["default"].text == "Footer"
    assert second_section.footers["even"].text == "Even footer"
    assert second_section.orientation == "landscape"
    assert second_section.page_width_pt == 792
    assert second_section.left_margin_pt == 72

    assert id_map["p_1"].getnext() is id_map["t_1"]
    assert next(id_map["p_2"].iter(qn("wp:inline"))) is id_map["img_1"]
    assert next(id_map["p_2"].iter(qn("wp:anchor"))) is id_map["img_2"]
    assert hashlib.sha256(source.read_bytes()).digest() == before


def test_empty_and_missing_styles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Read an empty document and a package that has no style part."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    source = tmp_path / "empty.docx"
    document = Document()
    document.save(source)
    blueprint, id_map = analyze_docx(source)
    assert blueprint.elements == []
    assert id_map == {}
    assert blueprint.sections[0].headers["default"].text == ""
    assert blueprint.sections[0].footers["default"].images == []

    document.add_paragraph("No styles")
    document.save(source)
    no_styles = tmp_path / "no-styles.docx"
    with ZipFile(source) as original, ZipFile(no_styles, "w") as simplified:
        for name in original.namelist():
            if name == "word/styles.xml":
                continue
            data = original.read(name)
            if name == "word/_rels/document.xml.rels":
                root = etree.fromstring(data)
                for relation in root:
                    if relation.get("Target") == "styles.xml":
                        root.remove(relation)
                data = etree.tostring(root)
            simplified.writestr(name, data)
    blueprint, _ = analyze_docx(no_styles)
    assert blueprint.elements[0].text == "No styles"
    assert blueprint.elements[0].style is None
    assert blueprint.styles == []


def test_corrupt_file_and_unsupported_extension(tmp_path: Path) -> None:
    """Report corrupt documents and reject extensions outside the registry."""
    corrupt = tmp_path / "broken.docx"
    corrupt.write_bytes(b"not an Office package")
    with pytest.raises(InvalidDocxError, match="Cannot read DOCX"):
        analyze_docx(corrupt)
    with pytest.raises(UnsupportedDocumentError, match="Unsupported"):
        get_handler("file.pptx")


def test_edit_plan_schema() -> None:
    """Validate all action tags and reject a negative table coordinate."""
    plan = EditPlan.model_validate({"actions": [
        {"action": "set_text", "element_id": "p_1", "text": "New text"},
        {"action": "replace_with_image", "element_id": "img_1", "image_path": "image.png"},
        {"action": "insert_paragraph_after", "element_id": "t_1", "text": "Next"},
        {"action": "delete_element", "element_id": "p_2"},
        {"action": "set_table_cell", "element_id": "t_1", "row": 0, "col": 1, "text": "Cell"},
        {"action": "add_table_row", "element_id": "t_1", "cells": ["First", "Second"]},
    ]})
    assert len(plan.actions) == 6
    with pytest.raises(ValidationError):
        EditPlan.model_validate({"actions": [
            {"action": "set_table_cell", "element_id": "t_1", "row": -1, "col": 0, "text": ""}
        ]})


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice is optional")
def test_rendered_pages_and_cli(tmp_path: Path) -> None:
    """Exercise real conversion and the JSON CLI when LibreOffice is installed."""
    document = Document()
    document.add_paragraph("Unique text on the opening page")
    document.add_page_break()
    document.add_paragraph("Different text on the next page")
    source = tmp_path / "pages.docx"
    document.save(source)
    script = Path(__file__).resolve().parents[2] / "scripts" / "analyze.py"
    completed = subprocess.run(
        [sys.executable, str(script), str(source)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
        timeout=45,
    )
    blueprint = json.loads(completed.stdout)
    assert [item["approx_page"] for item in blueprint["elements"]] == [1, None, 2]
