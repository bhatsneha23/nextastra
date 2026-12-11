from copy import deepcopy

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from backend.app.analyzers.fields import field_display
from backend.app.appliers.errors import InvalidTargetError
from backend.app.appliers.paragraphs import paragraph_runs
from backend.app.schemas.blueprint import Blueprint, ParagraphElement
from backend.app.schemas.edit_plan import ParagraphTextTarget, SetTextFormat


def _selection(text: str, fragment: str | None) -> tuple[int, int]:
    """Find a unique, case-sensitive character span."""
    if fragment is None:
        if not text.strip():
            raise InvalidTargetError("The target has no editable text")
        return 0, len(text)
    start = text.find(fragment)
    if start < 0 or text.find(fragment, start + 1) >= 0:
        reason = "matches more than once" if start >= 0 else "was not found"
        raise InvalidTargetError(f"The specified text {reason}; provide one exact, unique passage")
    return start, start + len(fragment)


def resolve_text_targets(blueprint: Blueprint, action: SetTextFormat) -> list[str]:
    """Resolve explicit body paragraph IDs from the original document."""
    paragraphs = [element for element in blueprint.elements if isinstance(element, ParagraphElement)]
    if isinstance(action.target, ParagraphTextTarget):
        if action.target.element_id.startswith(("hdr_", "ftr_")):
            paragraphs = [
                paragraph for section in blueprint.sections
                for story in (*section.headers.values(), *section.footers.values())
                for paragraph in story.paragraphs
            ]
        paragraph = next((item for item in paragraphs if item.id == action.target.element_id), None)
        if paragraph is None:
            raise InvalidTargetError(f"Unknown paragraph: {action.target.element_id}")
        _selection(paragraph.text, action.target.text)
        if action.source_color and not any(
            run.text.strip() and (run.effective.color or "").upper() == action.source_color.upper()
            for run in paragraph.runs
        ):
            raise InvalidTargetError(f"{paragraph.id} has no text with source color {action.source_color}")
        return [paragraph.id]

    styles = {style.id: style.heading_level for style in blueprint.styles}
    requested = set(action.target.levels)
    selected = [paragraph for paragraph in paragraphs
                if paragraph.text.strip() and styles.get(paragraph.style) in requested]
    missing = requested - {styles.get(paragraph.style) for paragraph in selected}
    if missing:
        levels = ", ".join(str(level) for level in sorted(missing))
        raise InvalidTargetError(f"No nonempty body headings use the selected Word heading levels: {levels}")
    return [paragraph.id for paragraph in selected]


def _set_font(run: Run, action: SetTextFormat) -> bool:
    """Set the requested font properties and detect direct XML changes."""
    original = run.element.xml
    if action.size_pt is not None:
        run.font.size = Pt(action.size_pt)
        size_cs = run.element.rPr.find(qn("w:szCs"))
        if size_cs is None:
            size_cs = OxmlElement("w:szCs")
            run.element.rPr.insert_element_before(
                size_cs, "w:highlight", "w:u", "w:effect", "w:bdr", "w:shd", "w:fitText",
                "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang", "w:eastAsianLayout",
                "w:specVanish", "w:oMath", "w:rPrChange",
            )
        size_cs.set(qn("w:val"), str(int(action.size_pt * 2)))
    if action.color is not None:
        run.font.color.rgb = RGBColor.from_string(action.color[1:])
        color = run.element.rPr.find(qn("w:color"))
        for name in ("themeTint", "themeShade"):
            color.attrib.pop(qn(f"w:{name}"), None)
    if action.bold is not None:
        run.font.bold = action.bold
        run.font.cs_bold = action.bold
    if action.italic is not None:
        run.font.italic = action.italic
        run.font.cs_italic = action.italic
    return original != run.element.xml


def format_paragraph(
    paragraph: Paragraph, action: SetTextFormat, colors: list[str | None] | None = None,
) -> bool:
    """Format text runs, splitting plain runs only at exact selection boundaries."""
    permitted = {qn(f"w:{name}") for name in (
        "pPr", "r", "hyperlink", "bookmarkStart", "bookmarkEnd", "proofErr",
        "commentRangeStart", "commentRangeEnd",
    )}
    if field_display(paragraph._element)[1] or any(node.tag not in permitted for node in paragraph._element):
        raise InvalidTargetError("Formatting fields or wrapped paragraph content is unsupported")
    runs = paragraph_runs(paragraph)
    fragment = action.target.text if isinstance(action.target, ParagraphTextTarget) else None
    start, end = _selection(paragraph.text, fragment)
    if "".join(run.text for run in runs) != paragraph.text:
        raise InvalidTargetError("The paragraph contains text outside its editable runs")
    offset = 0
    changed = False
    for index, run in enumerate(runs):
        text = run.text
        left, right = max(0, start - offset), min(len(text), end - offset)
        offset += len(text)
        has_text = text[left:right].strip() or run.element.find(qn("w:t")) is not None
        if left >= right or not has_text:
            continue
        if action.source_color and (colors is None or (colors[index] or "").upper() != action.source_color.upper()):
            continue
        if left == 0 and right == len(text):
            changed = _set_font(run, action) or changed
            continue
        if any(node.tag not in {qn("w:rPr"), qn("w:t")} for node in run.element):
            raise InvalidTargetError("The selection crosses a run with non-text content; choose a whole run")
        formatted = Run(deepcopy(run.element), paragraph)
        if not _set_font(formatted, action):
            continue
        for segment, template in (
            (text[:left], run), (text[left:right], formatted), (text[right:], run),
        ):
            if segment:
                copy = Run(deepcopy(template.element), paragraph)
                copy.text = segment
                run.element.addprevious(copy.element)
        run.element.getparent().remove(run.element)
        changed = True
    if action.source_color and not changed:
        raise InvalidTargetError("The source color no longer matches the selected text")
    return changed
