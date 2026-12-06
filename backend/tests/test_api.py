import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.agents.llm import FakeLLM
from backend.app.analyzers import pages
from backend.app.config import Settings
from backend.app.db.models import Citation
from backend.app.main import create_app
from backend.app.schemas.edit_plan import EditPlan
from backend.tests.test_docx import PNG


def _docx(text: str = "Original") -> bytes:
    """Generate valid DOCX bytes for an upload."""
    document = Document()
    document.add_paragraph(text)
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def _client(tmp_path: Path, plans: list[object], limit: int = 100_000) -> TestClient:
    """Use a separate database and storage directory for each test."""
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        storage_dir=tmp_path / "uploads", max_upload_bytes=limit,
    )
    return TestClient(create_app(settings, llm=FakeLLM(plans)))


def _new_session(client: TestClient) -> str:
    """Create a session and return its opaque identifier."""
    response = client.post("/sessions")
    assert response.status_code == 201
    return response.json()["id"]


def _set_text(text: str, target: str = "p_1") -> dict:
    """Create a fake planner response that sets paragraph text."""
    return {"actions": [{"action": "set_text", "element_id": target, "text": text}]}


def test_upload_edit_download_and_follow_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the original and version one unchanged while editing its copy."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    original = _docx()
    plans = [
        _set_text("Café version one"),
        {"actions": [{
            "action": "replace_text", "element_id": "p_1", "find": "one", "replace": "two",
        }]},
    ]
    with _client(tmp_path, plans) as client:
        session_id = _new_session(client)
        assert [item["id"] for item in client.get("/sessions").json()] == [session_id]
        upload = client.post(f"/sessions/{session_id}/upload", files={"file": ("résumé.docx", original)})
        assert upload.status_code == 201 and upload.json()["filename"] == "résumé.docx"

        first = client.post(f"/sessions/{session_id}/messages", json={"content": "Set the first paragraph"})
        assert first.status_code == 200, first.text
        assert first.json()["version"] == 1 and first.json()["errors"] == []
        first_url = f"/artifacts/{first.json()['artifact_id']}/download"
        first_download = client.get(first_url)
        assert first_download.status_code == 200
        assert "document-v1.docx" in first_download.headers["content-disposition"]
        assert Document(BytesIO(first_download.content)).paragraphs[0].text == "Café version one"

        second = client.post(f"/sessions/{session_id}/messages", json={"content": "Now change one to two"})
        assert second.status_code == 200, second.text
        assert second.json()["version"] == 2
        second_download = client.get(f"/artifacts/{second.json()['artifact_id']}/download")
        assert Document(BytesIO(second_download.content)).paragraphs[0].text == "Café version two"
        assert client.get(first_url).content == first_download.content
        messages = client.get(f"/sessions/{session_id}/messages").json()
        assert [item["role"] for item in messages] == ["user", "assistant", "user", "assistant"]

    stored = list((tmp_path / "uploads" / "files").iterdir())
    assert len(stored) == 1 and stored[0].name != "résumé.docx"
    assert stored[0].read_bytes() == original


def test_bad_uploads_and_http_errors(tmp_path: Path) -> None:
    """Reject missing sessions, path traversal, invalid archives, and oversized files."""
    with _client(tmp_path, [], limit=50_000) as client:
        session_id = _new_session(client)
        url = f"/sessions/{session_id}/upload"
        unknown = client.post("/sessions/absent/upload", files={"file": ("a.docx", b"invalid")})
        assert unknown.status_code == 404
        blank = client.post(f"/sessions/{session_id}/messages", json={"content": "  "})
        assert blank.status_code == 422
        no_upload = client.post(f"/sessions/{session_id}/messages", json={"content": "Edit"})
        assert no_upload.status_code == 400
        assert client.get("/artifacts/absent/download").status_code == 404

        empty_zip = BytesIO()
        with ZipFile(empty_zip, "w") as archive:
            archive.writestr("files.txt", "Not a Word document")
        cases = [
            ("wrong.txt", _docx(), 400, "Only .docx"),
            ("wrong.docx", b"not a ZIP", 400, "readable DOCX"),
            ("missing.docx", empty_zip.getvalue(), 400, "word/document.xml"),
            ("../escape.docx", _docx(), 400, "path components"),
            ("large.docx", b"x" * 50_001, 413, "size limit"),
        ]
        for filename, data, code, message in cases:
            response = client.post(url, files={"file": (filename, data)})
            assert response.status_code == code, response.text
            assert message in response.json()["detail"]
        assert not list((tmp_path / "uploads" / "files").iterdir())


def test_image_uploads_are_checked_and_scoped_to_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Allow image edits by session-scoped IDs and reject arbitrary paths."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)

    class ImagePlanner(FakeLLM):
        """Use an authorized uploaded image when the graph supplies an ID."""

        def plan(self, system: str, prompt: str) -> EditPlan:
            """Create an edit without access to server paths."""
            references = json.loads(prompt)["image_refs"]
            return EditPlan.model_validate({"actions": [{
                "action": "replace_with_image", "element_id": "p_1",
                "image_path": references[0] if references else "../../secrets.png",
            }]})

    config = Settings(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        storage_dir=tmp_path / "uploads",
    )
    with TestClient(create_app(config, llm=ImagePlanner())) as client:
        first, second = _new_session(client), _new_session(client)
        for session_id in (first, second):
            response = client.post(
                f"/sessions/{session_id}/upload", files={"file": ("input.docx", _docx())},
            )
            assert response.status_code == 201
        image_url = f"/sessions/{first}/upload"
        invalid = client.post(image_url, files={"file": ("image.png", b"not an image")}, data={"kind": "image"})
        assert invalid.status_code == 400
        image = client.post(image_url, files={"file": ("image.png", PNG)}, data={"kind": "image"})
        assert image.status_code == 201 and image.json()["kind"] == "image"
        edited = client.post(f"/sessions/{first}/messages", json={"content": "Use my uploaded image"})
        assert edited.status_code == 200, edited.text
        downloaded = client.get(f"/artifacts/{edited.json()['artifact_id']}/download")
        assert len(Document(BytesIO(downloaded.content)).inline_shapes) == 1
        failed = client.post(f"/sessions/{second}/messages", json={"content": "Use an image"})
        assert failed.status_code == 422
        assert failed.json()["artifact_id"] is None
        assert "uploaded to this session" in failed.json()["errors"][0]


def test_citations_persist_with_the_artifact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Return document citations and save them with their version metadata."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    with _client(tmp_path, [_set_text("Earth has oceans [C1]")]) as client:
        session_id = _new_session(client)
        response = client.post(
            f"/sessions/{session_id}/upload", files={"file": ("earth.docx", _docx("Earth has oceans"))},
        )
        assert response.status_code == 201
        result = client.post(f"/sessions/{session_id}/messages", json={"content": "Add facts about Earth"})
        assert result.status_code == 200, result.text
        artifact = result.json()["artifact_id"]
        assert result.json()["citations"][0]["filename"] == "earth.docx"
        with client.app.state.session_factory() as database:
            citation = database.scalar(select(Citation).where(Citation.artifact_id == artifact))
            assert citation.id == "C1" and citation.element_id == "p_1"


def test_keyless_ui_commands_and_persisted_versions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Use default local commands and read back the metadata needed by the UI."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    settings = Settings(
        llm_provider="fake", fake_edit_plan=None,
        database_url=f"sqlite:///{(tmp_path / 'keyless.db').as_posix()}",
        storage_dir=tmp_path / "files",
    )
    with TestClient(create_app(settings)) as client:
        session_id = _new_session(client)
        base = f"/sessions/{session_id}"
        original = _docx("Original")
        assert client.post(f"{base}/upload", files={"file": ("sample.docx", original)}).status_code == 201
        details = client.get(base).json()
        assert details["document"]["filename"] == "sample.docx"
        assert details["paragraphs"] == [{
            "id": "p_1", "text_preview": "Original", "text_length": 8, "truncated": False,
        }]
        first = client.post(f"{base}/messages", json={"content": "Set p_1 to First draft"}).json()
        second = client.post(f"{base}/messages", json={"content": 'Replace "draft" with "edition"'}).json()
        versions = [item for item in client.get(f"{base}/messages").json() if item["artifact_id"]]
        assert [(item["version"], item["artifact_id"]) for item in versions] == [
            (1, first["artifact_id"]), (2, second["artifact_id"]),
        ]
        for result, text in ((first, "First draft"), (second, "First edition")):
            artifact = client.get(f"/artifacts/{result['artifact_id']}/download")
            assert Document(BytesIO(artifact.content)).paragraphs[0].text == text
        assert client.get(base).json()["paragraphs"][0]["text_preview"] == "First edition"


def test_citations_follow_their_surviving_markers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep citations on the versions that contain their markers and preserve earlier records."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    plans = [
        _set_text("Earth has oceans [C1]"), _set_text("New title", "p_2"), _set_text("No reference"),
    ]
    doc = Document()
    doc.add_paragraph("Earth has oceans")
    doc.add_paragraph("Title")
    stream = BytesIO()
    doc.save(stream)
    with _client(tmp_path, plans) as client:
        session_id = _new_session(client)
        base = f"/sessions/{session_id}"
        assert client.post(f"{base}/upload", files={"file": ("earth.docx", stream.getvalue())}).status_code == 201
        for request in ("Add facts about oceans", "Change the title", "Change the first paragraph"):
            response = client.post(f"{base}/messages", json={"content": request})
            assert response.status_code == 200, response.text
        history = client.get(f"{base}/messages").json()
        saved = [message for message in history if message["artifact_id"]]
        assert [(message["version"], [item["id"] for item in message["citations"]]) for message in saved] == [
            (1, ["C1"]), (2, ["C1"]), (3, []),
        ]
