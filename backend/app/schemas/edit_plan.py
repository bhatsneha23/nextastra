from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, StrictBool, StringConstraints, model_validator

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


class ParagraphTextTarget(BaseModel):
    """Format all text in a body paragraph or one exact literal match within it."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["paragraph"]
    element_id: Annotated[str, StringConstraints(pattern=r"^(?:p|hdr|ftr)_[1-9][0-9]*$")]
    text: Annotated[str, StringConstraints(min_length=1)] | None = None


class HeadingStylesTarget(BaseModel):
    """Select one or more built-in Word heading levels explicitly."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["heading_styles"]
    levels: Annotated[list[Annotated[int, Field(strict=True, ge=1, le=9)]], Field(min_length=1, max_length=9)]


class SetTextFormat(BaseModel):
    """Change only the specified direct run font properties."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["set_text_format"]
    target: Annotated[ParagraphTextTarget | HeadingStylesTarget, Field(discriminator="kind")]
    size_pt: Annotated[float, Field(strict=True, ge=1, le=1638, multiple_of=0.5, allow_inf_nan=False)] | None = None
    color: Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")] | None = None
    source_color: Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")] | None = None
    bold: StrictBool | None = None
    italic: StrictBool | None = None

    @model_validator(mode="after")
    def require_properties(self) -> "SetTextFormat":
        """Reject empty formatting changes and duplicate style levels."""
        if all(getattr(self, name) is None for name in ("size_pt", "color", "bold", "italic")):
            raise ValueError("Specify at least one font property")
        if self.source_color is not None and (
            self.color is None or self.source_color.upper() == self.color.upper()
            or not isinstance(self.target, ParagraphTextTarget) or self.target.text is not None
            or any(value is not None for value in (self.size_pt, self.bold, self.italic))
        ):
            raise ValueError("A source-color edit requires a different destination color and a whole paragraph target")
        if isinstance(self.target, HeadingStylesTarget) and len(set(self.target.levels)) != len(self.target.levels):
            raise ValueError("Specify each heading level only once")
        return self


EditAction = Annotated[
    SetText | ReplaceText | ReplaceWithImage | ReplaceImage | InsertParagraphAfter
    | DeleteElement | SetTableCell | AddTableRow | SetHeaderText | SetFooterText | SetTextFormat,
    Field(discriminator="action"),
]


class EditPlan(BaseModel):
    """Ordered actions that application code can apply to a document."""

    actions: list[EditAction]
    allow_field_overwrite: bool = False
    clarification_required: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None

    @model_validator(mode="after")
    def clarification_has_no_actions(self) -> "EditPlan":
        """Keep clarification and file editing mutually exclusive."""
        if self.clarification_required and self.actions:
            raise ValueError("A clarification cannot include edit actions")
        return self
