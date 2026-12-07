from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class SessionInfo(BaseModel):
    """A conversation and its creation timestamp."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime


class UploadInfo(BaseModel):
    """The stored file reference and its original name."""

    file_id: str
    filename: str
    kind: Literal["docx", "image"]


class PptxTextFormatting(BaseModel):
    """Direct formatting on a text run; unset values inherit from the theme or layout."""

    font: str | None
    size_pt: float | None
    color: str | None
    bold: bool | None
    italic: bool | None


class PptxShapeInfo(BaseModel):
    """A PowerPoint shape's ID, type, name, and bounded text preview."""

    shape_id: int
    name: str
    type: str
    text: str
    text_length: int
    truncated: bool
    formatting: list[PptxTextFormatting]


class PptxSlideInfo(BaseModel):
    """The title and shapes found on one slide."""

    slide_number: int
    title: str
    shapes: list[PptxShapeInfo]


class PptxAnalysisInfo(BaseModel):
    """Read-only analysis returned for an uploaded PPTX."""

    filename: str
    slide_count: int
    slides: list[PptxSlideInfo]


class ParagraphReference(BaseModel):
    """A paragraph ID and a short preview for choosing an edit target."""

    id: str
    text_preview: str
    text_length: int
    truncated: bool


class MessageRequest(BaseModel):
    """User instructions for one editing turn."""

    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12_000)]


class CitationInfo(BaseModel):
    """A citation and the location of its supporting source."""

    id: str
    title: str
    url: str | None = None
    filename: str | None = None
    element_id: str | None = None


class MessageInfo(BaseModel):
    """A previously saved conversation message."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    role: Literal["user", "assistant"]
    content: str
    artifact_id: str | None
    created_at: datetime
    version: int | None = None
    citations: list[CitationInfo] = Field(default_factory=list)


class MessageResult(BaseModel):
    """The assistant response, output version, citations, and errors."""

    reply: str
    artifact_id: str | None = None
    version: int | None = None
    citations: list[CitationInfo] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    formatted_element_ids: list[str] = Field(default_factory=list)


class SessionDetails(SessionInfo):
    """Files available to the selected editing session."""

    document: UploadInfo | None = None
    active_version: int | None = None
    images: list[UploadInfo] = Field(default_factory=list)
    paragraphs: list[ParagraphReference] = Field(default_factory=list)
