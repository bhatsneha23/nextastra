from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from docx.document import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.parts.story import StoryPart
from docx.shared import Inches
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml.etree import _Element

from backend.app.analyzers.docx import effective_run_colors, load_docx
from backend.app.analyzers.fields import field_display
from backend.app.analyzers.fonts import child
from backend.app.appliers.errors import (
    DocxEditError, FieldOverwriteError, InvalidTargetError, TableIndexError, UnknownTargetError,
)
from backend.app.appliers.images import image_stream, replace_inline
from backend.app.appliers.paragraphs import (
    replace_paragraph_text, reset_paragraph, set_paragraph_text, strip_paragraph_identity,
)
from backend.app.appliers.text_format import format_paragraph, resolve_text_targets
from backend.app.handlers.base import ElementMap
from backend.app.schemas.blueprint import Blueprint
from backend.app.schemas.edit_plan import (
    AddTableRow, DeleteElement, EditAction, EditPlan, InsertParagraphAfter, ReplaceImage,
    ReplaceText, ReplaceWithImage, SetFooterText, SetHeaderText, SetTableCell, SetText, SetTextFormat,
)

TARGET_TYPES = {
    "set_text": {"p"}, "replace_text": {"p"}, "replace_with_image": {"p"},
    "replace_image": {"img"}, "insert_paragraph_after": {"p", "t"},
    "delete_element": {"p", "t", "img"}, "set_table_cell": {"t"}, "add_table_row": {"t"},
    "set_header_text": {"hdr"}, "set_footer_text": {"ftr"},
}


def _root(node: _Element) -> _Element:
    """Find the current attached root, even for a node detached from its document."""
    return next(reversed(list(node.iterancestors())), node)


def _remove(node: _Element) -> None:
    """Remove a node while retaining a paragraph's section break, if present."""
    if child(node, "w:pPr/w:sectPr") is not None:
        Paragraph(node, None).clear()
    else:
        node.getparent().remove(node)


def _delete(node: _Element) -> None:
    """Delete a block or its image-only paragraph, leaving mixed text in place."""
    if node.tag != qn("wp:inline"):
        _remove(node)
        return
    drawing = node.getparent()
    paragraph = next(node.iterancestors(qn("w:p")), None)
    if paragraph is not None and paragraph.getparent().tag == qn("w:body") and (
        next(paragraph.iter(qn("w:txbxContent"), qn("wp:anchor")), None) is None
        and not field_display(paragraph)[0].strip()
        and sum(1 for _ in paragraph.iter(qn("w:drawing"))) == 1
    ):
        _remove(paragraph)
    else:
        drawing.remove(node)
        if not len(drawing):
            drawing.getparent().remove(drawing)


def _set_cell(table: Table, row_index: int, col_index: int, text: str) -> None:
    """Set a populated grid coordinate while preserving cell and run properties."""
    if row_index >= len(table.rows):
        raise TableIndexError(f"Table row {row_index} is out of range")
    row = table.rows[row_index]
    column = col_index - row.grid_cols_before
    if column < 0 or column >= len(row.cells):
        raise TableIndexError(f"Table column {col_index} is out of range or omitted")
    cell = row.cells[column]
    _check_read_only_descendants(cell._element)
    if not cell.paragraphs:
        cell.add_paragraph()
    set_paragraph_text(cell.paragraphs[0], text, preserve_fields=True)
    for paragraph in cell.paragraphs[1:]:
        set_paragraph_text(paragraph, "", preserve_fields=True)


def _add_row(table: Table, cells: list[str]) -> None:
    """Clone the last row's cell layout and format, then supply fresh cell contents."""
    if not table.rows:
        raise TableIndexError("Cannot clone a row from an empty table")
    template = table.rows[-1]._tr
    original_cells = template.tc_lst
    if len(cells) != len(original_cells):
        raise TableIndexError(f"New row needs {len(original_cells)} cell values")
    if any(child(cell, "w:tcPr/w:vMerge") is not None for cell in original_cells):
        raise TableIndexError("Cannot clone a template row with vertically merged cells")
    row = deepcopy(template)
    template.addnext(row)
    for cell, text in zip(row.tc_lst, cells):
        for block in list(cell):
            if block.tag not in {qn("w:tcPr"), qn("w:p")}:
                cell.remove(block)
        for index, node in enumerate(cell.p_lst):
            strip_paragraph_identity(node)
            reset_paragraph(Paragraph(node, table), text if index == 0 else "")
        if not cell.p_lst:
            Paragraph(cell.add_p(), table).add_run(text)


def _check_read_only_descendants(node: _Element) -> None:
    """Prevent destructive edits from implicitly removing a read-only shape."""
    if next(node.iter(qn("wp:anchor"), qn("w:txbxContent")), None) is not None:
        raise InvalidTargetError("The target contains a read-only floating image or text box")


def apply_action(
    action: EditAction, document: Document, ids: ElementMap, stories: dict[_Element, StoryPart],
    allow_field_overwrite: bool,
) -> None:
    """Apply one action to its original live XML target."""
    node = ids.get(action.element_id)
    story = stories.get(_root(node)) if node is not None else None
    if node is None or story is None:
        raise UnknownTargetError(f"Unknown or deleted target: {action.element_id}")
    if node.tag in {qn("wp:anchor"), qn("w:txbxContent")}:
        raise InvalidTargetError(f"Target is read-only: {action.element_id}")
    kind = action.element_id.split("_", 1)[0]
    if kind not in TARGET_TYPES[action.action]:
        raise InvalidTargetError(f"{action.action} does not fit target {action.element_id}")
    if isinstance(action, (DeleteElement, SetText, ReplaceWithImage)):
        _check_read_only_descendants(node)
    if isinstance(action, DeleteElement):
        _delete(node)
        ids.pop(action.element_id)
        return
    if isinstance(action, ReplaceImage):
        replace_inline(node, story, action.image_path, action.keep_aspect_ratio)
        return
    if isinstance(action, (SetTableCell, AddTableRow)):
        table = Table(node, document)
        if isinstance(action, SetTableCell):
            _set_cell(table, action.row, action.col, action.text)
        else:
            _add_row(table, action.cells)
        return
    paragraph = Paragraph(node, document)
    if isinstance(action, (SetHeaderText, SetFooterText)):
        _, has_fields = field_display(node)
        if has_fields and not allow_field_overwrite:
            raise FieldOverwriteError(f"Target {action.element_id} contains a field")
        set_paragraph_text(paragraph, action.text, preserve_fields=True)
    elif isinstance(action, SetText):
        set_paragraph_text(paragraph, action.text)
    elif isinstance(action, ReplaceText):
        replace_paragraph_text(paragraph, action.find, action.replace)
    elif isinstance(action, ReplaceWithImage):
        image = image_stream(action.image_path)
        paragraph.clear()
        width = Inches(action.width_inches) if action.width_inches is not None else None
        paragraph.add_run().add_picture(image, width=width)
    elif isinstance(action, InsertParagraphAfter):
        template = node
        if node.tag == qn("w:tbl"):
            template = next(node.iter(qn("w:p")), None)
            if template is None:
                template = OxmlElement("w:p")
        clone = deepcopy(template)
        strip_paragraph_identity(clone)
        inserted = Paragraph(clone, document)
        reset_paragraph(inserted, action.text)
        if action.style is not None:
            try:
                inserted.style = action.style
            except (KeyError, ValueError) as exc:
                raise InvalidTargetError(f"Unknown paragraph style: {action.style}") from exc
        node.addnext(clone)


def apply_plan(document: Document, ids: ElementMap, plan: EditPlan, blueprint: Blueprint) -> list[str]:
    """Apply a complete plan to an in-memory original document tree."""
    if plan.clarification_required:
        raise InvalidTargetError(plan.clarification_required)
    stories = {document.element: document.part}
    stories.update({
        part.element: part for part in document.part.related_parts.values()
        if isinstance(part, StoryPart)
    })
    formatted: dict[str, None] = {}
    for action in plan.actions:
        if not isinstance(action, SetTextFormat):
            apply_action(action, document, ids, stories, plan.allow_field_overwrite)
            continue
        for identifier in resolve_text_targets(blueprint, action):
            node = ids.get(identifier)
            if node is None or _root(node) not in stories:
                raise UnknownTargetError(f"Unknown or deleted target: {identifier}")
            paragraph = Paragraph(node, document)
            colors = effective_run_colors(document, paragraph) if action.source_color else None
            if format_paragraph(paragraph, action, colors):
                formatted[identifier] = None
    return [identifier for identifier in formatted if identifier in ids]


def apply_edits(
    input_path: str | Path, edit_plan: EditPlan, output_path: str | Path, *,
    check_plan: Callable[[Blueprint, EditPlan], list[str]] | None = None,
    check_output: Callable[[Document, Path], list[str]] | None = None,
) -> list[str]:
    """Apply edits atomically to a separate output, keeping input bytes unchanged."""
    source, output = Path(input_path), Path(output_path)
    if output.suffix.lower() != ".docx":
        raise DocxEditError("Output must have a .docx extension")
    if source.resolve() == output.resolve() or (output.exists() and source.exists() and output.samefile(source)):
        raise DocxEditError("Output must be a different file from the input DOCX")
    document, blueprint, ids = load_docx(source)
    if check_plan is not None:
        errors = check_plan(blueprint, edit_plan)
        if errors:
            raise DocxEditError("\n".join(errors))
    formatted = apply_plan(document, ids, edit_plan, blueprint)
    try:
        with TemporaryDirectory(prefix=".docx-edit-", dir=output.parent) as directory:
            staging = Path(directory) / "edited.docx"
            document.save(staging)
            if check_output is not None:
                errors = check_output(document, staging)
                if errors:
                    raise DocxEditError("\n".join(errors))
            staging.replace(output)
    except OSError as exc:
        raise DocxEditError(f"Cannot save DOCX output: {output}") from exc
    return formatted
