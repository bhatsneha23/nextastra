from hashlib import sha256
from itertools import zip_longest
from pathlib import Path

from docx.document import Document
from docx.oxml.ns import qn
from docx.parts.story import StoryPart
from lxml.etree import _Element

from backend.app.analyzers.docx import load_docx
from backend.app.analyzers.fonts import child, value
from backend.app.appliers.docx_applier import apply_plan
from backend.app.appliers.errors import DocxEditError
from backend.app.handlers.base import InvalidDocxError
from backend.app.schemas.edit_plan import EditPlan
from backend.app.validators.edit_plan import validate_edit_plan

XmlSignature = tuple[str, tuple[tuple[str, str], ...], str | None, tuple["XmlSignature", ...]]
REL_NS = qn("r:id").split("}", 1)[0] + "}"


def _xml_signature(node: _Element, part: StoryPart) -> XmlSignature:
    """Compare XML by expanded names and resolve relationship IDs to their targets."""
    attributes = []
    for name, content in node.attrib.items():
        if name.startswith(REL_NS) and content in part.rels:
            relation = part.rels[content]
            if relation.is_external:
                content = relation.target_ref
            else:
                content = sha256(relation.target_part.blob).hexdigest()
        attributes.append((name, content))
    text = node.text
    if node.tag not in {qn("w:t"), qn("w:instrText")} and text and not text.strip():
        text = None
    return (
        node.tag, tuple(sorted(attributes)), text,
        tuple(_xml_signature(item, part) for item in node if isinstance(item.tag, str)),
    )


def _margins(document: Document) -> list[dict[str, str]]:
    """Get per-section page and header/footer margin settings."""
    result = []
    for section in document.sections:
        node = child(section._sectPr, "w:pgMar")
        result.append(dict(node.attrib) if node is not None else {})
    return result


def _stories(document: Document, kind: str) -> list[dict[str, XmlSignature]]:
    """Compare each section's story variants, including links and field XML."""
    result = []
    for section in document.sections:
        variants = {}
        for reference in section._sectPr.findall(qn(f"w:{kind}Reference")):
            relationship_id = value(reference, "r:id")
            if relationship_id:
                part = document.part.related_parts[relationship_id]
                variants[value(reference, "w:type") or "default"] = _xml_signature(part.element, part)
        result.append(variants)
    return result


def compare_output(expected: Document, output_path: str | Path) -> list[str]:
    """Reopen a saved DOCX and compare its content with the expected edited tree."""
    try:
        actual, _, _ = load_docx(output_path)
    except InvalidDocxError as exc:
        return [f"Output is not a readable DOCX: {exc}"]

    errors = []
    if _margins(expected) != _margins(actual):
        errors.append("Output page margins differ from the original")
    for kind in ("header", "footer"):
        if _stories(expected, kind) != _stories(actual, kind):
            errors.append(f"Output {kind} content, formatting, or fields differ from the plan")

    expected_body = (node for node in expected.element.body if node.tag != qn("w:sectPr"))
    actual_body = (node for node in actual.element.body if node.tag != qn("w:sectPr"))
    for index, (left, right) in enumerate(zip_longest(expected_body, actual_body), start=1):
        if left is None or right is None or (
            _xml_signature(left, expected.part) != _xml_signature(right, actual.part)
        ):
            errors.append(f"Output body differs from the requested edits at block {index}")
            break
    return errors


def validate_output(
    original_path: str | Path, output_path: str | Path, plan: EditPlan,
) -> list[str]:
    """Check that the saved DOCX contains the planned edits and preserves protected content."""
    try:
        expected, blueprint, ids = load_docx(original_path)
    except InvalidDocxError as exc:
        return [f"Original is not a readable DOCX: {exc}"]
    errors = validate_edit_plan(blueprint, plan)
    if errors:
        return errors
    try:
        apply_plan(expected, ids, plan, blueprint)
    except DocxEditError as exc:
        return [f"Cannot verify the requested edits: {exc}"]
    return compare_output(expected, output_path)
