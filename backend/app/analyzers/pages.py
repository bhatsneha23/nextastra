import logging
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf

from backend.app.schemas.blueprint import Blueprint, ImageElement

logger = logging.getLogger(__name__)


def assign_approx_pages(path: Path, blueprint: Blueprint) -> None:
    """Match normalized body text to pages in an optional LibreOffice render."""
    soffice = shutil.which("soffice")
    if soffice is None or not any(
        element.text.strip()
        for element in blueprint.elements
        if not isinstance(element, ImageElement)
    ):
        return

    try:
        with TemporaryDirectory(prefix="docx-pages-") as directory:
            work = Path(directory)
            source = work / "input.docx"
            shutil.copyfile(path, source)
            subprocess.run(
                [
                    soffice,
                    f"-env:UserInstallation={(work / 'profile').as_uri()}",
                    "--headless", "--convert-to", "pdf", "--outdir", directory, str(source),
                ],
                check=True,
                capture_output=True,
                timeout=30,
            )
            with pymupdf.open(work / "input.pdf") as pdf:
                page_text = ["".join(page.get_text().casefold().split()) for page in pdf]
    except (OSError, subprocess.SubprocessError, pymupdf.FileDataError) as exc:
        logger.warning("Could not estimate DOCX pages (%s)", type(exc).__name__)
        return

    pages_by_id: dict[str, int | None] = {}
    page_index = 0
    offset = 0
    for element in blueprint.elements:
        if isinstance(element, ImageElement):
            element.approx_page = pages_by_id.get(element.parent_id) if element.parent_id else None
            continue

        needle = "".join(element.text.casefold().split())
        if needle:
            for index in range(page_index, len(page_text)):
                found = page_text[index].find(needle, offset if index == page_index else 0)
                if found >= 0:
                    element.approx_page = index + 1
                    page_index, offset = index, found + len(needle)
                    break
        pages_by_id[element.id] = element.approx_page
