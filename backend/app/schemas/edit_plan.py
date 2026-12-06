from typing import Annotated, Literal

from pydantic import BaseModel, Field, NonNegativeInt, StringConstraints

ElementId = Annotated[str, StringConstraints(min_length=1)]
ImagePath = Annotated[str, StringConstraints(min_length=1)]


class SetText(BaseModel):
    """Replace a paragraph's text."""

    action: Literal["set_text"]
    element_id: ElementId
    text: str


class ReplaceWithImage(BaseModel):
    """Replace a paragraph’s contents with a picture."""

    action: Literal["replace_with_image"]
    element_id: ElementId
    image_path: ImagePath
    width_inches: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None


class ReplaceText(BaseModel):
    """Replace occurrences of a substring in a paragraph."""

    action: Literal["replace_text"]
    element_id: ElementId
    find: Annotated[str, StringConstraints(min_length=1)]
    replace: str


class ReplaceImage(BaseModel):
    """Change an inline image while retaining its displayed position."""

    action: Literal["replace_image"]
    element_id: ElementId
    image_path: ImagePath
    keep_aspect_ratio: bool = False


class SetHeaderText(BaseModel):
    """Set editable text in a header paragraph."""

    action: Literal["set_header_text"]
    element_id: ElementId
    text: str


class SetFooterText(BaseModel):
    """Set editable text in a footer paragraph."""

    action: Literal["set_footer_text"]
    element_id: ElementId
    text: str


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
    element_id: ElementId
    row: NonNegativeInt
    col: NonNegativeInt
    text: str


class AddTableRow(BaseModel):
    """Add a row with the given cell text."""

    action: Literal["add_table_row"]
    element_id: ElementId
    cells: list[str]


EditAction = Annotated[
    SetText | ReplaceText | ReplaceWithImage | ReplaceImage | InsertParagraphAfter
    | DeleteElement | SetTableCell | AddTableRow | SetHeaderText | SetFooterText,
    Field(discriminator="action"),
]


class EditPlan(BaseModel):
    """Ordered actions that application code can apply to a document."""

    actions: list[EditAction]
    allow_field_overwrite: bool = False
