from io import BytesIO
from pathlib import Path
from struct import error as StructError

from docx.image.exceptions import InvalidImageStreamError, UnexpectedEndOfFileError, UnrecognizedImageError
from docx.image.image import Image
from docx.oxml.ns import qn
from docx.parts.story import StoryPart
from lxml.etree import _Element

from backend.app.analyzers.fonts import child
from backend.app.appliers.errors import InvalidImageError, InvalidTargetError


def image_stream(path: str) -> BytesIO:
    """Read and check a PNG or JPEG before inserting it into a DOCX."""
    source = Path(path)
    if source.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
        raise InvalidImageError(f"Expected a PNG or JPEG image: {source}")
    try:
        image = Image.from_file(str(source))
    except (OSError, InvalidImageStreamError, UnexpectedEndOfFileError,
            UnrecognizedImageError, StructError, ValueError) as exc:
        raise InvalidImageError(f"Cannot read image: {source}") from exc
    expected = "image/png" if source.suffix.lower() == ".png" else "image/jpeg"
    if image.content_type != expected:
        raise InvalidImageError(f"Image contents do not match the file extension: {source}")
    return BytesIO(image.blob)


def replace_inline(node: _Element, part: StoryPart, path: str, keep_aspect_ratio: bool) -> None:
    """Replace an inline drawing's image relationship and optionally scale its height."""
    picture = node.find(f".//{qn('pic:pic')}")
    blip = child(picture, "pic:blipFill/a:blip")
    if blip is None:
        raise InvalidTargetError("The inline drawing has no picture data to replace")
    relationship, image = part.get_or_add_image(image_stream(path))
    blip.set(qn("r:embed"), relationship)
    blip.attrib.pop(qn("r:link"), None)
    if keep_aspect_ratio:
        extent = child(node, "wp:extent")
        if extent is None or extent.get("cx") is None:
            raise InvalidTargetError("The inline drawing has no width to preserve")
        width = int(extent.get("cx"))
        height = str(round(width * image.px_height / image.px_width))
        extent.set("cy", height)
        transform = child(picture, "pic:spPr/a:xfrm/a:ext")
        if transform is not None:
            transform.set("cy", height)
