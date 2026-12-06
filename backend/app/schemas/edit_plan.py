from typing import Annotated, Literal

from pydantic import BaseModel, Field, NonNegativeInt, StringConstraints

ElementId = Annotated[str, StringConstraints(pattern=r"^(p|t|img)_[1-9][0-9]*$")]
ParagraphId = Annotated[str, StringConstraints(pattern=r"^p_[1-9][0-9]*$")]
TableId = Annotated[str, StringConstraints(pattern=r"^t_[1-9][0-9]*$")]


class SetText(BaseModel):
    """Replace a paragraph's text."""

    action: Literal["set_text"]
    element_id: ParagraphId
    text: str


class ReplaceWithImage(BaseModel):
    """Replace a paragraph or image using an image path."""

    action: Literal["replace_with_image"]
    element_id: ElementId
    image_path: Annotated[str, StringConstraints(min_length=1)]


class InsertParagraphAfter(BaseModel):
    """Insert a paragraph after the target element."""

    action: Literal["insert_paragraph_after"]
    element_id: ElementId
    text: str
    style: str | None = None


class DeleteElement(BaseModel):
    """Remove a target element."""

    action: Literal["delete_element"]
    element_id: ElementId


class SetTableCell(BaseModel):
    """Set a table cell using zero-based row and column indices."""

    action: Literal["set_table_cell"]
    element_id: TableId
    row: NonNegativeInt
    col: NonNegativeInt
    text: str


class AddTableRow(BaseModel):
    """Add a row with the given cell text."""

    action: Literal["add_table_row"]
    element_id: TableId
    cells: list[str]


EditAction = Annotated[
    SetText | ReplaceWithImage | InsertParagraphAfter | DeleteElement | SetTableCell | AddTableRow,
    Field(discriminator="action"),
]


class EditPlan(BaseModel):
    """Ordered actions that application code can apply to a document."""

    actions: list[EditAction]
