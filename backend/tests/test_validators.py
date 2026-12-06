from pathlib import Path

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches

from backend.app.analyzers.docx import load_docx
from backend.app.appliers.errors import DocxEditError
from backend.app.handlers.registry import get_handler
from backend.app.schemas.edit_plan import EditPlan
from backend.app.validators.docx_output import validate_output
from backend.app.validators.edit_plan import validate_edit_plan


@pytest.fixture
def validation_source(tmp_path: Path) -> Path:
    """Generate ten non-empty elements, spacing, a header, and a field footer."""
    source = tmp_path / "original.docx"
    document = Document()
    document.sections[0].left_margin = Inches(1.2)
    for index in range(1, 11):
        document.add_paragraph(f"Paragraph {index}")
    for _ in range(20):
        document.add_paragraph()
    header = document.sections[0].header.paragraphs[0]
    header.text = "Original header"
    footer = document.sections[0].footer.paragraphs[0]
    footer.text = "Page "
    footer._element.append(parse_xml(
        f'<w:fldSimple {nsdecls("w")} w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple>'
    ))
    document.save(source)
    return source


def _plan(*actions: dict[str, object], allow_fields: bool = False) -> EditPlan:
    """Build a plan for validator tests."""
    return EditPlan.model_validate({"actions": actions, "allow_field_overwrite": allow_fields})


def test_plan_validates_original_ids_types_images_and_fields(validation_source: Path) -> None:
    """Return readable errors for every invalid target or resource in a plan."""
    _, blueprint, _ = load_docx(validation_source)
    invalid = _plan(
        {"action": "set_text", "element_id": "p_999", "text": "Unknown"},
        {"action": "set_table_cell", "element_id": "p_1", "row": 0, "col": 0, "text": "Wrong type"},
        {"action": "replace_with_image", "element_id": "p_2", "image_path": "test.gif"},
        {"action": "replace_with_image", "element_id": "p_3", "image_path": "missing.png"},
        {"action": "set_footer_text", "element_id": "ftr_1", "text": "Page number"},
    )
    issues = validate_edit_plan(blueprint, invalid)
    assert len(issues) == 5
    assert "p_999" in issues[0] and "does not exist" in issues[0]
    assert "target type" in issues[1]
    assert "PNG or JPEG" in issues[2]
    assert "Cannot read image" in issues[3]
    assert "allow_field_overwrite" in issues[4]
    valid = _plan(
        {"action": "set_header_text", "element_id": "hdr_1", "text": "New header"},
        {"action": "set_footer_text", "element_id": "ftr_1", "text": "New footer"},
        allow_fields=True,
    )
    assert get_handler(validation_source).validate_edit_plan(blueprint, valid) == []


def test_delete_limit_excludes_spacing_and_allows_thirty_percent(validation_source: Path) -> None:
    """Treat the threshold as inclusive and ignore empty spacing paragraphs."""
    _, blueprint, _ = load_docx(validation_source)
    actions = [{"action": "delete_element", "element_id": f"p_{index}"} for index in range(1, 5)]
    spacing = {"action": "delete_element", "element_id": "p_14"}
    assert validate_edit_plan(blueprint, _plan(*actions[:3], spacing)) == []
    errors = validate_edit_plan(blueprint, _plan(*actions, spacing))
    assert len(errors) == 1 and "4 of 10" in errors[0]


def test_handler_validates_and_publishes_expected_output(validation_source: Path, tmp_path: Path) -> None:
    """Verify a plan after deletion and insertion change the output IDs."""
    plan = _plan(
        {"action": "delete_element", "element_id": "p_2"},
        {"action": "insert_paragraph_after", "element_id": "p_3", "text": "Inserted"},
        {"action": "set_text", "element_id": "p_4", "text": "Updated"},
        {"action": "set_footer_text", "element_id": "ftr_1", "text": "P. "},
        allow_fields=True,
    )
    handler = get_handler(validation_source)
    output = tmp_path / "edited.docx"
    handler.apply_edits(validation_source, output, plan)
    assert handler.validate_output(validation_source, output, plan) == []
    edited = Document(output)
    assert [p.text for p in edited.paragraphs[:4]] == [
        "Paragraph 1", "Paragraph 3", "Inserted", "Updated",
    ]
    footer = edited.sections[0].footer.paragraphs[0]
    assert footer.text == "P. "
    assert footer._element.find(qn("w:fldSimple")).get(qn("w:instr")) == "PAGE"


def test_output_reports_unreadable_and_incorrect_content(validation_source: Path, tmp_path: Path) -> None:
    """Detect a broken file and an output missing all requested body changes."""
    edited = tmp_path / "edited.docx"
    plan = _plan({"action": "set_text", "element_id": "p_1", "text": "Updated"})
    edited.write_bytes(b"broken")
    assert "not a readable DOCX" in validate_output(validation_source, edited, plan)[0]
    assert "body differs" in validate_output(validation_source, validation_source, plan)[0]


def test_output_reports_margins_header_footer_and_field_changes(
    validation_source: Path, tmp_path: Path,
) -> None:
    """Catch unrelated layout and story changes even when the body edit is present."""
    plan = _plan({"action": "set_text", "element_id": "p_1", "text": "Updated"})
    output = tmp_path / "edited.docx"
    handler = get_handler(validation_source)
    handler.apply_edits(validation_source, output, plan)
    edited = Document(output)
    section = edited.sections[0]
    section.left_margin = Inches(0.5)
    section.header.paragraphs[0].text = "Wrong header"
    field = section.footer.paragraphs[0]._element.find(qn("w:fldSimple"))
    field.set(qn("w:instr"), "NUMPAGES")
    edited.save(output)
    errors = handler.validate_output(validation_source, output, plan)
    assert len(errors) == 3
    assert any("margins" in issue for issue in errors)
    assert any("header" in issue for issue in errors)
    assert any("footer" in issue and "fields" in issue for issue in errors)


def test_handler_rejects_invalid_plan_without_replacing_existing_output(
    validation_source: Path, tmp_path: Path,
) -> None:
    """Leave the existing output untouched when the plan exceeds the deletion limit."""
    output = tmp_path / "edited.docx"
    output.write_bytes(b"prior output")
    plan = _plan(*(
        {"action": "delete_element", "element_id": f"p_{index}"} for index in range(1, 5)
    ))
    with pytest.raises(DocxEditError, match="limit is 30%"):
        get_handler(validation_source).apply_edits(validation_source, output, plan)
    assert output.read_bytes() == b"prior output"
