from pathlib import Path
from typing import BinaryIO, Literal
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

from backend.app.analyzers.docx import load_docx
from backend.app.appliers.errors import InvalidImageError
from backend.app.appliers.images import image_stream
from backend.app.db.models import new_id
from backend.app.handlers.base import InvalidDocxError

UploadKind = Literal["docx", "image"]
DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class UploadError(ValueError):
    """An upload is unusable or violates the configured limit."""


class UploadTooLargeError(UploadError):
    """The upload or its expanded document exceeds the size cap."""


def validate_filename(filename: str, kind: UploadKind) -> str:
    """Reject path-like filenames and return an allowed lowercase extension."""
    if (
        not filename or len(filename) > 255 or filename in {".", ".."}
        or any(char in filename for char in ("/", "\\", ":"))
        or any(ord(char) < 32 or ord(char) == 127 for char in filename)
    ):
        raise UploadError("Upload must have a plain filename without path components")
    extension = Path(filename).suffix.lower()
    allowed = {".docx"} if kind == "docx" else {".png", ".jpg", ".jpeg"}
    if extension not in allowed:
        raise UploadError("Only .docx files are accepted" if kind == "docx" else "Only PNG and JPEG images are accepted")
    return extension


def validate_pptx_filename(filename: str) -> str:
    """Reject unsafe names and accept only PowerPoint presentation files."""
    if (
        not filename or len(filename) > 255 or filename in {".", ".."}
        or any(char in filename for char in ("/", "\\", ":"))
        or any(ord(char) < 32 or ord(char) == 127 for char in filename)
    ):
        raise UploadError("Upload must have a plain filename without path components")
    if Path(filename).suffix.lower() != ".pptx":
        raise UploadError("Only .pptx files are accepted")
    return ".pptx"


def _validate_docx(path: Path, limit: int) -> None:
    """Check the DOCX archive and reject oversized or encrypted entries."""
    try:
        with ZipFile(path) as archive:
            entries = archive.infolist()
            if "word/document.xml" not in archive.namelist():
                raise UploadError("The ZIP does not contain word/document.xml")
            # Bound both ZIP metadata and expanded bytes to limit archive-bomb processing.
            if len(entries) > 10_000 or sum(entry.file_size for entry in entries) > limit * 20:
                raise UploadTooLargeError("The expanded DOCX exceeds the archive size limit")
            if any(entry.flag_bits & 1 for entry in entries):
                raise UploadError("Encrypted DOCX uploads are unsupported")
        load_docx(path)
    except (BadZipFile, InvalidDocxError, NotImplementedError, RuntimeError, CompressionError) as exc:
        raise UploadError("Upload is not a readable DOCX file") from exc


class FileStorage:
    """Store immutable uploads and generated artifacts under separate directories."""

    def __init__(self, root: Path) -> None:
        """Create an application-controlled storage directory."""
        self.files = (root / "files").resolve()
        self.artifacts = (root / "artifacts").resolve()
        self.files.mkdir(parents=True, exist_ok=True)
        self.artifacts.mkdir(parents=True, exist_ok=True)

    def store(self, stream: BinaryIO, filename: str, kind: UploadKind, limit: int) -> Path:
        """Copy a capped upload to a random name and validate its contents."""
        extension = validate_filename(filename, kind)
        path = self.files / f"{new_id()}{extension}"
        created = False
        try:
            with path.open("xb") as output:
                created = True
                count = 0
                while data := stream.read(min(64 * 1024, limit + 1 - count)):
                    count += len(data)
                    if count > limit:
                        raise UploadTooLargeError(f"Upload exceeds the {limit}-byte size limit")
                    output.write(data)
            if kind == "docx":
                _validate_docx(path, limit)
            else:
                image_stream(str(path)).close()
        except (UploadError, InvalidImageError, OSError) as exc:
            if created:
                path.unlink(missing_ok=True)
            if isinstance(exc, UploadError):
                raise
            if isinstance(exc, InvalidImageError):
                raise UploadError("Upload is not a readable PNG or JPEG image") from exc
            raise UploadError("Could not store the uploaded file") from exc
        return path
