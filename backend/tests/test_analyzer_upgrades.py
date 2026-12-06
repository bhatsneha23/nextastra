import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Pt, RGBColor

from backend.app.analyzers import pages
from backend.app.analyzers.compact import to_compact
from backend.app.analyzers.docx import analyze_docx


def test_effective_fonts_and_columns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve run, character, paragraph, document default, and theme settings."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    document = Document()
    base = document.styles.add_style("Base", WD_STYLE_TYPE.PARAGRAPH)
    base.font.name = "Georgia"
    base.font.size = Pt(15)
    base.font.bold = True
    derived = document.styles.add_style("Derived", WD_STYLE_TYPE.PARAGRAPH)
    derived.base_style = base
    derived.font.color.rgb = RGBColor.from_string("2468AC")
    emphasis = document.styles.add_style("Custom Emphasis", WD_STYLE_TYPE.CHARACTER)
    emphasis.font.italic = True
    paragraph = document.add_paragraph(style=derived)
    paragraph.add_run("Inherited", style=emphasis)
    override = paragraph.add_run(" Override")
    override.font.bold = False
    override.font.name = "Verdana"
    normal = document.add_paragraph("Theme default")
    theme_fonts = OxmlElement("w:rFonts")
    theme_fonts.set(qn("w:asciiTheme"), "majorAscii")
    normal.runs[0]._element.get_or_add_rPr().append(theme_fonts)
    document.add_paragraph("Document default")
    columns = document.sections[0]._sectPr.find(qn("w:cols"))
    columns.set(qn("w:num"), "2")
    path = tmp_path / "fonts.docx"
    document.save(path)

    blueprint, _ = analyze_docx(path)
    inherited, overridden = blueprint.elements[0].runs
    assert inherited.font is None and inherited.bold is None
    assert inherited.effective.model_dump() == {
        "font": "Georgia", "size_pt": 15, "bold": True, "italic": True, "color": "#2468AC",
    }
    assert overridden.effective.font == "Verdana"
    assert overridden.effective.bold is False
    styles = {style.name: style for style in blueprint.styles}
    assert styles["Derived"].font is None
    assert styles["Derived"].effective.font == "Georgia"
    assert blueprint.elements[1].runs[0].effective.font == "Calibri"
    assert blueprint.elements[2].runs[0].effective.size_pt == 11
    assert blueprint.sections[0].columns == 2


def test_fields_textboxes_and_compact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Expose editable story paragraph IDs and read-only text-box IDs."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    document = Document()
    paragraph = document.add_paragraph()
    paragraph.add_run("A" * 70)
    paragraph.add_run("B" * 70)
    for _ in range(3):
        document.add_paragraph()
    box_paragraph = document.add_paragraph()
    box_paragraph.add_run()._element.append(parse_xml(f"""
        <w:pict {nsdecls('w')} xmlns:v="urn:schemas-microsoft-com:vml">
          <v:shape><v:textbox><w:txbxContent>
            <w:p><w:r><w:t>Inside the shape</w:t></w:r></w:p>
          </w:txbxContent></v:textbox></v:shape>
        </w:pict>
    """))
    header = document.sections[0].header.paragraphs[0]
    header.text = "Header"
    footer = document.sections[0].footer.paragraphs[0]
    footer.text = "Page "
    footer._element.append(parse_xml(f"""
        <w:fldSimple {nsdecls('w')} w:instr=" PAGE \\* MERGEFORMAT ">
          <w:r><w:t>15</w:t></w:r>
        </w:fldSimple>
    """))
    footer.add_run(" of ")
    for tag, content in (
        ("begin", None), ("instruction", " NUMPAGES "), ("separate", None),
        ("result", "25"), ("end", None),
    ):
        run = footer.add_run()
        if tag == "result":
            run.text = content
        elif tag == "instruction":
            instruction = OxmlElement("w:instrText")
            instruction.text = content
            run._element.append(instruction)
        else:
            marker = OxmlElement("w:fldChar")
            marker.set(qn("w:fldCharType"), tag)
            run._element.append(marker)
    path = tmp_path / "structures.docx"
    document.save(path)

    blueprint, ids = analyze_docx(path)
    section = blueprint.sections[0]
    assert section.headers["default"].paragraphs[0].id == "hdr_1"
    field = section.footers["default"].paragraphs[0]
    assert field.id == "ftr_1" and field.contains_fields
    assert field.text == "Page {PAGE} of {NUMPAGES}"
    assert ids["ftr_1"].tag == qn("w:p")
    box = blueprint.elements[-1]
    assert box.type == "textbox" and box.read_only and box.text == "Inside the shape"
    assert ids[box.id].tag == qn("w:txbxContent")
    compact = to_compact(blueprint)
    assert compact[0]["text"] == "A" * 70 + "B" * 50
    assert set(compact[0]) == {
        "id", "type", "style", "font", "size_pt", "text", "text_truncated",
    }
    assert compact[1] == {"type": "empty", "count": 3, "first_id": "p_2"}
    assert compact[-1]["id"] == box.id


def test_cli_utf8_file_and_restricted_stdout(tmp_path: Path) -> None:
    """Emit portable JSON with a Unicode round trip even under ASCII stdout."""
    path = tmp_path / "unicode.docx"
    output = tmp_path / "blueprint.json"
    document = Document()
    document.add_paragraph("Café 🙂")
    document.save(path)
    script = Path(__file__).resolve().parents[2] / "scripts" / "analyze.py"
    command = [sys.executable, str(script), str(path), "--compact"]
    env = {**os.environ, "PYTHONIOENCODING": "ascii"}
    result = subprocess.run(command, capture_output=True, check=True, env=env, timeout=45)
    assert json.loads(result.stdout)[0]["text"] == "Café 🙂"
    subprocess.run([*command, "-o", str(output)], check=True, env=env, timeout=45)
    assert "Café 🙂" in output.read_text(encoding="utf-8")
