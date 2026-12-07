from io import BytesIO
import re
import shlex
from typing import Any
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

from lxml.etree import XMLSyntaxError
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.exc import PackageNotFoundError
from pptx.util import Pt


class InvalidPptxError(ValueError):
    """The input could not be read as a PowerPoint presentation."""


class PptxTooLargeError(ValueError):
    """The upload or expanded presentation exceeds the analysis limits."""


# Bound archive expansion and analysis output for user-supplied presentations.
MAX_ARCHIVE_ENTRIES = 10_000
MAX_SLIDES = 500
MAX_SHAPES = 10_000
MAX_TEXT_CHARS = 50_000
MAX_SHAPE_TEXT_CHARS = 2_000
DELETE_SLIDE = re.compile(r"delete slide ([1-9]\d*)", re.IGNORECASE)
SET_SHAPE_TEXT = re.compile(r"set slide ([1-9]\d*) shape ([1-9]\d*) to (.*)", re.IGNORECASE | re.DOTALL)
FORMAT_SHAPE = re.compile(r"format slide ([1-9]\d*) shape ([1-9]\d*) (.+)", re.IGNORECASE)
FORMAT_TITLE = re.compile(r"format title slide ([1-9]\d*) (.+)", re.IGNORECASE)


def _shape_paragraphs(shape: Any) -> list[Any]:
    """Get editable text paragraphs from a text frame or table shape."""
    if shape.has_text_frame:
        return list(shape.text_frame.paragraphs)
    if shape.has_table:
        return [
            paragraph
            for row in shape.table.rows
            for cell in row.cells
            for paragraph in cell.text_frame.paragraphs
        ]
    return []


def _shape_text(shape: Any) -> str:
    """Extract text from a text frame or table shape."""
    if shape.has_text_frame:
        return shape.text
    if shape.has_table:
        return "\n".join(
            "\t".join(cell.text for cell in row.cells)
            for row in shape.table.rows
        )
    return ""


def _shape_formatting(shape: Any) -> list[dict[str, object]]:
    """Summarize distinct direct run formatting found in a text-bearing shape."""
    formats: dict[tuple[object, ...], dict[str, object]] = {}
    for paragraph in _shape_paragraphs(shape):
        for run in paragraph.runs:
            try:
                rgb = run.font.color.rgb
                color = f"#{rgb}" if rgb is not None else None
            except (AttributeError, ValueError):
                color = None
            size = run.font.size.pt if run.font.size is not None else None
            style = {
                "font": run.font.name,
                "size_pt": size,
                "color": color,
                "bold": run.font.bold,
                "italic": run.font.italic,
            }
            key = tuple(style.values())
            formats.setdefault(key, style)
    return list(formats.values())[:100]


def analyze_pptx(data: bytes, *, max_upload_bytes: int) -> dict[str, Any]:
    """Return bounded slide and shape text without changing the uploaded file."""
    if not data:
        raise InvalidPptxError("The uploaded PPTX is empty")
    if len(data) > max_upload_bytes:
        raise PptxTooLargeError(f"Upload exceeds the {max_upload_bytes}-byte size limit")

    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if "ppt/presentation.xml" not in archive.namelist():
                raise InvalidPptxError("The ZIP does not contain ppt/presentation.xml")
            if len(entries) > MAX_ARCHIVE_ENTRIES or sum(item.file_size for item in entries) > max_upload_bytes * 20:
                raise PptxTooLargeError("The expanded PPTX exceeds the archive size limit")
            if any(item.flag_bits & 1 for item in entries):
                raise InvalidPptxError("Encrypted PPTX uploads are unsupported")

        presentation = Presentation(BytesIO(data))
    except PptxTooLargeError:
        raise
    except InvalidPptxError:
        raise
    except (
        BadZipFile, PackageNotFoundError, KeyError, ValueError, OSError, RuntimeError,
        CompressionError, XMLSyntaxError, IndexError, TypeError, AttributeError, NotImplementedError,
    ) as exc:
        raise InvalidPptxError("Upload is not a readable PPTX file") from exc

    if len(presentation.slides) > MAX_SLIDES:
        raise PptxTooLargeError(f"Presentation exceeds the {MAX_SLIDES}-slide analysis limit")

    slides = []
    remaining_text = MAX_TEXT_CHARS
    shape_count = 0
    for slide_number, slide in enumerate(presentation.slides, start=1):
        shape_count += len(slide.shapes)
        if shape_count > MAX_SHAPES:
            raise PptxTooLargeError(f"Presentation exceeds the {MAX_SHAPES}-shape analysis limit")

        title_shape = slide.shapes.title
        title = title_shape.text.strip()[:MAX_SHAPE_TEXT_CHARS] if title_shape is not None else ""
        shapes = []
        for shape in slide.shapes:
            text = _shape_text(shape)
            text_limit = min(MAX_SHAPE_TEXT_CHARS, remaining_text)
            visible_text = text[:text_limit]
            remaining_text -= len(visible_text)
            shapes.append({
                "shape_id": shape.shape_id,
                "name": shape.name,
                "type": str(shape.shape_type),
                "text": visible_text,
                "text_length": len(text),
                "truncated": len(visible_text) < len(text),
                "formatting": _shape_formatting(shape),
            })
        slides.append({
            "slide_number": slide_number,
            "title": title,
            "shapes": shapes,
        })

    return {"slide_count": len(slides), "slides": slides}


def _format_options(value: str) -> dict[str, Any]:
    """Parse and validate the supported explicit font-formatting options."""
    properties: dict[str, Any] = {}
    try:
        options = shlex.split(value)
    except ValueError as exc:
        raise InvalidPptxError("Check quotes in the formatting command") from exc
    for option in options:
        key, separator, raw = option.partition("=")
        if not separator or key not in {"font", "size", "color", "bold", "italic"} or key in properties:
            raise InvalidPptxError("Use font, size, color, bold, or italic once each as name=value")
        if key == "font":
            if not raw.strip() or len(raw) > 100:
                raise InvalidPptxError("Font name must contain 1 to 100 characters")
            properties[key] = raw
        elif key == "size":
            try:
                size = float(raw)
            except ValueError as exc:
                raise InvalidPptxError("Font size must be a number in points") from exc
            if not 1 <= size <= 400:
                raise InvalidPptxError("Font size must be between 1 and 400 points")
            properties[key] = size
        elif key == "color":
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", raw):
                raise InvalidPptxError("Color must be a six-digit RGB value such as #254678")
            properties[key] = raw[1:]
        else:
            if raw.lower() not in {"true", "false"}:
                raise InvalidPptxError(f"Use {key}=true or {key}=false")
            properties[key] = raw.lower() == "true"
    if not properties:
        raise InvalidPptxError("Specify at least one formatting property")
    return properties


def _apply_format(shape: Any, properties: dict[str, Any]) -> None:
    """Apply direct run formatting to every text run in a target shape."""
    paragraphs = _shape_paragraphs(shape)
    if not paragraphs:
        raise InvalidPptxError("The selected shape does not contain editable text")
    for paragraph in paragraphs:
        runs = paragraph.runs or [paragraph.add_run()]
        for run in runs:
            if "font" in properties:
                run.font.name = properties["font"]
            if "size" in properties:
                run.font.size = Pt(properties["size"])
            if "color" in properties:
                run.font.color.rgb = RGBColor.from_string(properties["color"])
            if "bold" in properties:
                run.font.bold = properties["bold"]
            if "italic" in properties:
                run.font.italic = properties["italic"]


def apply_pptx_command(data: bytes, command: str, *, max_upload_bytes: int) -> bytes:
    """Apply one explicit text or formatting command to a PPTX copy."""
    if len(command) > 12_000:
        raise InvalidPptxError("The PPTX command exceeds 12,000 characters")
    analyze_pptx(data, max_upload_bytes=max_upload_bytes)
    presentation = Presentation(BytesIO(data))

    if match := DELETE_SLIDE.fullmatch(command.strip()):
        slide_number = int(match.group(1))
        slides = presentation.slides._sldIdLst
        if slide_number > len(slides):
            raise InvalidPptxError(f"Slide {slide_number} does not exist")
        if len(slides) == 1:
            raise InvalidPptxError("A presentation must keep at least one slide")
        slide_id = slides[slide_number - 1]
        # python-pptx has no public slide-removal API; remove both references to avoid an orphaned slide part.
        presentation.part.drop_rel(slide_id.rId)
        slides.remove(slide_id)
    elif match := SET_SHAPE_TEXT.fullmatch(command.strip()):
        slide_number, shape_id, new_text = match.groups()
        slide_index, target_id = int(slide_number) - 1, int(shape_id)
        if slide_index >= len(presentation.slides):
            raise InvalidPptxError(f"Slide {slide_number} does not exist")
        slide = presentation.slides[slide_index]
        shape = next((item for item in slide.shapes if item.shape_id == target_id), None)
        if shape is None:
            raise InvalidPptxError(f"Shape {shape_id} does not exist on slide {slide_number}")
        if not shape.has_text_frame:
            raise InvalidPptxError("Text replacement currently requires a text-box or placeholder shape")
        shape.text = new_text
    else:
        match = FORMAT_TITLE.fullmatch(command.strip())
        is_title = match is not None
        if is_title:
            slide_number, raw_options = match.groups()
        else:
            match = FORMAT_SHAPE.fullmatch(command.strip())
            if match is None:
                raise InvalidPptxError(
                    'Use "Delete slide 3", "Set slide 1 shape 2 to New text", '
                    '"Format slide 1 shape 2 size=18 color=#254678", or '
                    '"Format title slide 1 size=28 bold=true"'
                )
            slide_number, shape_id, raw_options = match.groups()
        slide_index = int(slide_number) - 1
        if slide_index >= len(presentation.slides):
            raise InvalidPptxError(f"Slide {slide_number} does not exist")
        slide = presentation.slides[slide_index]
        if is_title:
            shape = slide.shapes.title
            if shape is None:
                raise InvalidPptxError(f"Slide {slide_number} has no title placeholder")
        else:
            target_id = int(shape_id)
            shape = next((item for item in slide.shapes if item.shape_id == target_id), None)
            if shape is None:
                raise InvalidPptxError(f"Shape {shape_id} does not exist on slide {slide_number}")
        _apply_format(shape, _format_options(raw_options))

    output = BytesIO()
    presentation.save(output)
    edited = output.getvalue()
    analyze_pptx(edited, max_upload_bytes=max_upload_bytes)
    return edited
