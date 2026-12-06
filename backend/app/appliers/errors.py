class DocxEditError(ValueError):
    """An edit plan could not be applied safely."""


class UnknownTargetError(DocxEditError):
    """A target ID does not identify a live element in the original document."""


class InvalidTargetError(DocxEditError):
    """The requested action does not fit its target."""


class InvalidImageError(DocxEditError):
    """The replacement image is unavailable, corrupt, or unsupported."""


class TableIndexError(DocxEditError):
    """A table coordinate or row shape does not fit the table."""


class FieldOverwriteError(DocxEditError):
    """A plan tried to change a field paragraph without explicit permission."""
