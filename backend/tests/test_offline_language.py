import json
from io import BytesIO
from pathlib import Path
from collections.abc import Iterator

import pytest
from docx import Document
from docx.enum.section import WD_SECTION_START
from docx.shared import RGBColor
from docx.oxml import OxmlElement
from fastapi.testclient import TestClient

from backend.app.agents.local_planner import LocalPlanner
from backend.app.agents.offline_language import document_index
from backend.app.analyzers import pages
from backend.app.analyzers.compact import to_compact
from backend.app.analyzers.docx import load_docx
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.schemas.edit_plan import EditPlan


@pytest.fixture
def source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Generate headings, a title, quoted content and two footer stories."""
    monkeypatch.setattr(pages.shutil, "which", lambda name: None)
    document = Document()
    document.add_paragraph("Status", "Title")
    for level in (1, 2, 1):
        document.add_heading(f"Heading {len(document.paragraphs)}", level)
    document.add_paragraph("draft, and review; then done.")
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "Untouched table"
    footer = document.sections[0].footer.paragraphs[0]
    footer.add_run("Red note ").font.color.rgb = RGBColor.from_string("FF0000")
    footer.add_run("Blue note").font.color.rgb = RGBColor.from_string("0000FF")
    section = document.add_section(WD_SECTION_START.NEW_PAGE)
    section.footer.is_linked_to_previous = False
    section.footer.paragraphs[0].add_run("Red second").font.color.rgb = RGBColor.from_string("FF0000")
    file = tmp_path / "source.docx"
    document.save(file)
    return file


def _plan(path: Path, request: str) -> EditPlan:
    """Supply only compact entries and exact-match metadata to the planner."""
    _, blueprint, _ = load_docx(path)
    return LocalPlanner().plan("", json.dumps({
        "request": request, "document": to_compact(blueprint, include_stories=True),
        "target_index": document_index(blueprint, request),
    }))


@pytest.mark.parametrize("request_text,target,size", [
    ("Make the third heading 14 points.", "p_4", 14),
    ("Please set the font size of the document title to 20 pt.", "p_1", 20),
    ("Change the title to 17.5 points", "p_1", 17.5),
    ("Set the font size to 19 for the second heading", "p_3", 19),
])
def test_language_variations(source: Path, request_text: str, target: str, size: float) -> None:
    """Match ordinary size phrases to precise IDs and values."""
    plan = _plan(source, request_text)
    assert [(action.target.element_id, action.size_pt) for action in plan.actions] == [(target, size)]


def test_multi_edit_and_quoted_punctuation(source: Path) -> None:
    """Keep punctuation and conjunctions in smart-quoted literals."""
    plan = _plan(source, "Replace ‘draft, and review; then done.’ with ‘final and signed.’ and make the title bold.")
    replace, bold = plan.actions
    assert (replace.find, replace.replace, replace.element_id) == ("draft, and review; then done.", "final and signed.", "p_5")
    assert bold.target.element_id == "p_1" and bold.bold is True


def _upload(client: TestClient, source: Path) -> str:
    """Create a session and upload the synthetic document."""
    base = "/sessions/" + client.post("/sessions").json()["id"]
    assert client.post(f"{base}/upload", files={"file": ("source.docx", source.read_bytes())}).status_code == 201
    return base


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    """Use keyless settings and an isolated database."""
    settings = Settings(
        _env_file=None, llm_provider="fake", fake_edit_plan=None,
        database_url="sqlite://", storage_dir=tmp_path / "storage",
    )
    with TestClient(create_app(settings)) as client:
        yield client


def _edit(client: TestClient, base: str, request: str) -> bytes:
    """Send a request and download the saved DOCX."""
    result = client.post(f"{base}/messages", json={"content": request})
    assert result.status_code == 200, result.text
    return client.get(f"/artifacts/{result.json()['artifact_id']}/download").content


def test_all_text_and_source_color_keep_precise_scope(
    source: Path, client: TestClient, tmp_path: Path,
) -> None:
    """Change all body runs and only the red footer runs; preserve the source."""
    before = source.read_bytes()
    base = _upload(client, source)
    output = _edit(client, base, "Change the size of all text to 23.")
    first = Document(BytesIO(output))
    assert all(run.font.size.pt == 23 for paragraph in first.paragraphs for run in paragraph.runs if run.text)
    assert first.tables[0].cell(0, 0).paragraphs[0].runs[0].font.size is None
    assert first.sections[0].footer.paragraphs[0].runs[0].font.size is None
    second = Document(BytesIO(_edit(client, base, "Change red to yellow in the footer of every page.")))
    colors = [[str(run.font.color.rgb) for run in section.footer.paragraphs[0].runs] for section in second.sections]
    assert colors == [["FFFF00", "0000FF"], ["FFFF00"]]
    assert second.paragraphs[0].runs[0].font.size.pt == 23
    assert next((tmp_path / "storage" / "files").glob("*.docx")).read_bytes() == before


@pytest.mark.parametrize("request_text", [
    "Make the title bold and turn the footer text yellow",
    "Make the ninth heading 14 points",
    "Make the title 20 points and make the title 24 points",
    "Replace 'draft' with 'final' and center the footer",
])
def test_invalid_multi_edit_never_publishes(
    source: Path, client: TestClient, tmp_path: Path, request_text: str,
) -> None:
    """Return a clarification and write no artifact for invalid combinations."""
    assert _plan(source, request_text).clarification_required
    base = _upload(client, source)
    result = client.post(f"{base}/messages", json={"content": request_text})
    assert result.status_code == 422 and result.json()["artifact_id"] is None
    assert not list((tmp_path / "storage" / "artifacts").glob("*.docx"))


def test_offline_mode_skips_research_route(source: Path, client: TestClient) -> None:
    """Avoid invoking research even when a quoted replacement contains its trigger words."""
    def unavailable(state: dict) -> dict:
        """Fail if a deterministic edit invokes any configured research."""
        pytest.fail("Offline editing must not call research")

    client.app.state.research = unavailable
    base = _upload(client, source)
    output = _edit(client, base, "Replace 'draft' with 'research' and make the title bold.")
    edited = Document(BytesIO(output))
    assert edited.paragraphs[0].runs[0].bold
    assert edited.paragraphs[4].text.startswith("research,")


def test_applier_failure_in_second_action_preserves_original(
    source: Path, client: TestClient, tmp_path: Path,
) -> None:
    """Reject a combined plan if a later, grounded target is read-only."""
    document = Document(source)
    document.sections[0].footer.paragraphs[0]._element.append(OxmlElement("w:fldSimple"))
    document.save(source)
    original = source.read_bytes()
    request = "Make the title 20 points and turn the footer text of every page yellow."
    assert len(_plan(source, request).actions) == 3
    base = _upload(client, source)
    result = client.post(f"{base}/messages", json={"content": request})
    assert result.status_code == 422 and "fields" in result.json()["errors"][0]
    assert not list((tmp_path / "storage" / "artifacts").glob("*.docx"))
    assert next((tmp_path / "storage" / "files").glob("*.docx")).read_bytes() == original
