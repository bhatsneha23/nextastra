from typing import Annotated, Literal

from pydantic import BaseModel, Field


class FontFormatting(BaseModel):
    """Font properties explicitly set on a run or style."""

    font: str | None = None
    size_pt: float | None = None
    bold: bool | None = None
    italic: bool | None = None
    color: str | None = None


class StyleInfo(FontFormatting):
    """A named style referenced by an element or run."""

    id: str
    name: str
    kind: Literal["paragraph", "character", "table"]
    based_on: str | None = None
    heading_level: int | None = None
    effective: FontFormatting = Field(default_factory=FontFormatting)


class RunInfo(FontFormatting):
    """Text and direct formatting of a Word run."""

    text: str
    style: str | None = None
    underline: bool | None = None
    effective: FontFormatting = Field(default_factory=FontFormatting)


class Element(BaseModel):
    """Identity and optional one-based page estimate."""

    id: str
    approx_page: int | None = None


class ParagraphElement(Element):
    """A body paragraph and its runs."""

    type: Literal["paragraph"] = "paragraph"
    style: str | None = None
    text: str
    runs: list[RunInfo]


class StoryParagraph(ParagraphElement):
    """An addressable header or footer paragraph."""

    contains_fields: bool = False


class TextboxElement(Element):
    """Text in a shape that can be inspected only."""

    type: Literal["textbox"] = "textbox"
    text: str
    parent_id: str | None = None
    read_only: bool = True


class ImageElement(Element):
    """A drawing and its displayed dimensions in English Metric Units."""

    type: Literal["image"] = "image"
    placement: Literal["inline", "floating"]
    width_emu: int | None = None
    height_emu: int | None = None
    parent_id: str | None = None


class TableElement(Element):
    """A table with cell text in row order."""

    type: Literal["table"] = "table"
    style: str | None = None
    rows: int
    cols: int
    cell_text: list[list[str]]
    text: str


class StoryInfo(BaseModel):
    """Header or footer content for a section and variant."""

    linked_to_previous: bool
    text: str
    images: list[ImageElement]
    paragraphs: list[StoryParagraph] = Field(default_factory=list)
    textboxes: list[TextboxElement] = Field(default_factory=list)


class SectionInfo(BaseModel):
    """Page setup in points and the available header/footer variants."""

    page_width_pt: float | None
    page_height_pt: float | None
    top_margin_pt: float | None
    right_margin_pt: float | None
    bottom_margin_pt: float | None
    left_margin_pt: float | None
    orientation: Literal["portrait", "landscape"]
    columns: int = 1
    headers: dict[str, StoryInfo]
    footers: dict[str, StoryInfo]


BodyElement = Annotated[
    ParagraphElement | TableElement | ImageElement | TextboxElement, Field(discriminator="type")
]


class Blueprint(BaseModel):
    """Serializable inspection results for a DOCX file."""

    sections: list[SectionInfo]
    styles: list[StyleInfo]
    elements: list[BodyElement]
