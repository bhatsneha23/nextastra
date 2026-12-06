from io import BytesIO
from pathlib import Path

import pytest
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.shared import Pt, RGBColor
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.agents.llm import FakeLLM
from backend.app.analyzers import pages
from backend.app.analyzers.compact import to_compact
from backend.app.analyzers.docx import load_docx
from backend.app.config import Settings
from backend.app.handlers.registry import get_handler
from backend.app.main import create_app
from backend.app.schemas.edit_plan import EditPlan


@pytest.fixture
def source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Generate multiple heading levels, a derived style, and mixed direct runs."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    document = Document()
    document.add_heading("Overview", 1)
    document.add_heading("Details", 2)
    document.add_heading("Notes", 3)
    custom = document.styles.add_style("Special", WD_STYLE_TYPE.PARAGRAPH)
    custom.base_style = document.styles["Heading 1"]
    document.add_paragraph("Derived heading", custom)
    paragraph = document.add_paragraph()
    r = paragraph.add_run("A unique ")
    r.font.name = "Georgia"
    r.font.size = Pt(12)
    r.underline = True
    r = paragraph.add_run("phrase remains.")
    r.font.name = "Arial"
    r.font.size = Pt(11)
    r.italic = True
    document.add_paragraph("again again")
    document.add_section().left_margin = Pt(62)
    path = tmp_path / "input.docx"
    document.save(path)
    return path


def _plan(target: dict, **properties: object) -> EditPlan:
    """Build a typed text-formatting action."""
    return EditPlan.model_validate({"actions": [{
        "action": "set_text_format", "target": target, **properties,
    }]})


def test_heading_levels_format_only_matching_body_runs(source: Path, tmp_path: Path) -> None:
    """Preserve shared styles, custom descendants and unselected paragraphs."""
    original = source.read_bytes()
    expected = Document(source)
    _, blueprint, _ = load_docx(source)
    assert [(entry["id"], entry["heading_level"]) for entry in to_compact(blueprint) if "heading_level" in entry] == [
        ("p_1", 1), ("p_2", 2), ("p_3", 3),
    ]
    target = {"kind": "heading_styles", "levels": [1, 2]}
    plan = _plan(target, size_pt=16.5, color="#A12345", bold=False, italic=True)
    output = tmp_path / "out.docx"
    handler = get_handler(source)
    assert handler.apply_edits(source, output, plan) == ["p_1", "p_2"]
    assert handler.validate_output(source, output, plan) == []
    saved = Document(output)
    for paragraph in saved.paragraphs[:2]:
        run = paragraph.runs[0]
        assert run.font.size.pt == 16.5 and str(run.font.color.rgb) == "A12345"
        assert run.bold is False and run.italic is True
    assert [p.style.style_id for p in saved.paragraphs] == [p.style.style_id for p in expected.paragraphs]
    assert [p._element.xml for p in saved.paragraphs[2:]] == [p._element.xml for p in expected.paragraphs[2:]]
    assert saved.styles.element.xml == expected.styles.element.xml
    assert saved.sections[-1].left_margin == expected.sections[-1].left_margin
    assert source.read_bytes() == original
    assert handler.apply_edits(output, tmp_path / "noop.docx", plan) == []


def test_exact_text_spans_multiple_runs_without_changing_other_formatting(source: Path, tmp_path: Path) -> None:
    """Split only at the selection boundaries while retaining the source properties."""
    output = tmp_path / "out.docx"
    plan = _plan({"kind": "paragraph", "element_id": "p_5", "text": "unique phrase"}, bold=True)
    assert get_handler(source).apply_edits(source, output, plan) == ["p_5"]
    runs = Document(output).paragraphs[4].runs
    assert [run.text for run in runs] == ["A ", "unique ", "phrase", " remains."]
    assert [run.bold for run in runs] == [None, True, True, None]
    assert [run.font.name for run in runs] == ["Georgia", "Georgia", "Arial", "Arial"]
    assert [run.font.size.pt for run in runs] == [12, 12, 11, 11]
    assert [run.underline for run in runs] == [True, True, None, None]
    assert [run.italic for run in runs] == [None, None, True, True]


@pytest.mark.parametrize("target,properties", [
    ({"kind": "paragraph", "element_id": "p_1"}, {"size_pt": 12.2}),
    ({"kind": "paragraph", "element_id": "p_1"}, {"color": "red"}),
    ({"kind": "paragraph", "element_id": "p_1"}, {"alignment": "center"}),
    ({"kind": "paragraph", "element_id": "p_1"}, {}),
    ({"kind": "heading_styles", "levels": [1, 1]}, {"bold": True}),
    ({"kind": "paragraph", "element_id": "t_1"}, {"bold": True}),
])
def test_reject_invalid_format_schema(target: dict, properties: dict) -> None:
    """Reject malformed, empty, or unsupported operations at the schema boundary."""
    with pytest.raises(ValidationError):
        _plan(target, **properties)


@pytest.mark.parametrize("request_text", [
    'Format p_6 text "again" bold=true',
    'Format headings 1,9 italic=true',
    'Format p_99 color=#112233',
    'Make the heading bold',
    'Make the heading on page 2 bold',
])
def test_no_key_invalid_or_ambiguous_targets_do_not_create_artifacts(
    source: Path, tmp_path: Path, request_text: str,
) -> None:
    """Return a useful error for missing, ambiguous, and unsupported targets."""
    with TestClient(create_app(_settings(tmp_path))) as client:
        base = _upload(client, source)
        response = client.post(f"{base}/messages", json={"content": request_text})
        assert response.status_code == 422, response.text
        assert response.json()["errors"] and response.json()["artifact_id"] is None
        assert response.json()["formatted_element_ids"] == []
    assert not list((tmp_path / "storage" / "artifacts").glob("*.docx"))


def _settings(tmp_path: Path) -> Settings:
    """Isolate the test API and choose the keyless default."""
    return Settings(
        llm_provider="fake", fake_edit_plan=None,
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        storage_dir=tmp_path / "storage",
    )


def _upload(client: TestClient, source: Path) -> str:
    """Upload a fixture within a fresh owned session."""
    base = "/sessions/" + client.post("/sessions").json()["id"]
    assert client.post(f"{base}/upload", files={"file": (source.name, source.read_bytes())}).status_code == 201
    return base


def test_keyless_all_headings_reports_changes_and_keeps_prior_version(source: Path, tmp_path: Path) -> None:
    """Exercise both local formatting commands and download immutable results."""
    with TestClient(create_app(_settings(tmp_path))) as client:
        base = _upload(client, source)
        first = client.post(f"{base}/messages", json={"content": "Format all headings size=18"})
        assert first.status_code == 200, first.text
        assert first.json()["formatted_element_ids"] == ["p_1", "p_2", "p_3"]
        assert "p_1, p_2, p_3" in client.get(f"{base}/messages").json()[-1]["content"]
        url = f"/artifacts/{first.json()['artifact_id']}/download"
        prior = client.get(url).content
        second = client.post(f"{base}/messages", json={"content": 'Format p_5 text "unique phrase" bold=true'})
        assert second.status_code == 200 and second.json()["formatted_element_ids"] == ["p_5"]
        latest = client.get(f"/artifacts/{second.json()['artifact_id']}/download").content
        assert client.get(url).content == prior
        assert Document(BytesIO(latest)).paragraphs[0].runs[0].font.size.pt == 18


def test_provider_plan_cannot_guess_paragraph_or_add_font_properties(source: Path, tmp_path: Path) -> None:
    """Reject an otherwise valid plan when its scope was not requested."""
    llm = FakeLLM([_plan({"kind": "paragraph", "element_id": "p_1"}, bold=True, italic=True)])
    with TestClient(create_app(_settings(tmp_path), llm=llm)) as client:
        base = _upload(client, source)
        for instruction in ("Make the heading bold", "Make p_1 bold"):
            result = client.post(f"{base}/messages", json={"content": instruction})
            assert result.status_code == 422 and result.json()["artifact_id"] is None


def test_unsupported_split_cannot_publish_an_artifact(source: Path, tmp_path: Path) -> None:
    """Fail safely when an exact passage requires splitting a run with a tab."""
    document = Document(source)
    document.add_paragraph().add_run("Before\tAfter")
    document.save(source)
    with TestClient(create_app(_settings(tmp_path))) as client:
        base = _upload(client, source)
        result = client.post(f"{base}/messages", json={"content": 'Format p_8 text "After" italic=true'})
        assert result.status_code == 422
        assert "non-text content" in result.json()["errors"][0]
        assert result.json()["artifact_id"] is None
    assert not list((tmp_path / "storage" / "artifacts").glob("*.docx"))


def test_validator_detects_unrequested_formatting_change(source: Path, tmp_path: Path) -> None:
    """Reopen the output and reject an unrelated formatting change."""
    handler = get_handler(source)
    plan = _plan({"kind": "heading_styles", "levels": [1]}, color="#123456")
    output = tmp_path / "out.docx"
    handler.apply_edits(source, output, plan)
    edited = Document(output)
    edited.paragraphs[1].runs[0].bold = True
    edited.save(output)
    assert handler.validate_output(source, output, plan)
