from copy import deepcopy
import re

from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from lxml.etree import _Element

from backend.app.analyzers.fonts import child, value
from backend.app.appliers.errors import InvalidTargetError

RUN_TEXT_TAGS = {qn(f"w:{name}") for name in ("t", "tab", "br", "cr", "noBreakHyphen")}


def paragraph_runs(paragraph: Paragraph) -> list[Run]:
    """Collect paragraph runs in visible order, including hyperlinks."""
    return [
        run for item in paragraph.iter_inner_content()
        for run in ((item,) if isinstance(item, Run) else item.runs)
    ]


def _editable_runs(paragraph: Paragraph) -> list[Run]:
    """Exclude the instruction, markers, and cached result of complex fields."""
    depth = 0
    editable = []
    for run in paragraph_runs(paragraph):
        markers = list(run.element.iter(qn("w:fldChar")))
        if not markers and depth == 0 and child(run.element, "w:instrText") is None:
            editable.append(run)
        for marker in markers:
            marker_type = value(marker, "w:fldCharType")
            if marker_type == "begin":
                depth += 1
            elif marker_type == "end":
                depth = max(0, depth - 1)
    return editable


def _set_visible_text(run: Run, text: str) -> None:
    """Change a run's text without removing drawings or other non-text children."""
    existing = [node for node in run.element if node.tag in RUN_TEXT_TAGS]
    index = run.element.index(existing[0]) if existing else len(run.element)
    for node in existing:
        run.element.remove(node)
    temporary = deepcopy(run.element)
    temporary.text = text
    for node in temporary:
        if node.tag in RUN_TEXT_TAGS:
            run.element.insert(index, node)
            index += 1


def set_paragraph_text(paragraph: Paragraph, text: str, preserve_fields: bool = False) -> None:
    """Set text with the first editable run's formatting."""
    runs = _editable_runs(paragraph) if preserve_fields else paragraph_runs(paragraph)
    if not runs:
        run = paragraph.add_run(text)
        if preserve_fields:
            after_properties = int(paragraph._element.pPr is not None)
            paragraph._element.insert(after_properties, run.element)
        return
    first, *remaining = runs
    if preserve_fields:
        _set_visible_text(first, text)
        for run in remaining:
            _set_visible_text(run, "")
    else:
        first.text = text
        for run in remaining:
            run.element.getparent().remove(run.element)


def replace_paragraph_text(paragraph: Paragraph, find: str, replacement: str) -> None:
    """Replace literal matches while distributing new text across touched runs."""
    runs = paragraph_runs(paragraph)
    starts = []
    offset = 0
    for run in runs:
        starts.append((offset, offset + len(run.text)))
        offset += len(run.text)
    text = "".join(run.text for run in runs)
    matches = list(re.finditer(re.escape(find), text))
    if not matches:
        raise InvalidTargetError(f"Text to replace was not found: {find!r}")
    for match in reversed(matches):
        start, end = match.span()
        spans = [(run, max(start, left) - left, min(end, right) - left)
                 for run, (left, right) in zip(runs, starts)
                 if max(start, left) < min(end, right)]
        rest = replacement
        for index, (run, left, right) in enumerate(spans):
            amount = right - left if index < len(spans) - 1 else len(rest)
            _set_visible_text(run, run.text[:left] + rest[:amount] + run.text[right:])
            rest = rest[amount:]


def reset_paragraph(paragraph: Paragraph, text: str) -> None:
    """Fill a cloned paragraph with fresh content and the first run's formatting."""
    runs = paragraph_runs(paragraph)
    formatting = runs[0].element.rPr if runs else None
    paragraph.clear()
    run = paragraph.add_run(text)
    if formatting is not None:
        run.element.insert(0, deepcopy(formatting))


def strip_paragraph_identity(node: _Element) -> None:
    """Remove cloned paragraph identities and section break properties."""
    for name in list(node.attrib):
        if name.endswith("}paraId") or name.endswith("}textId"):
            del node.attrib[name]
    section = child(node, "w:pPr/w:sectPr")
    if section is not None:
        section.getparent().remove(section)
