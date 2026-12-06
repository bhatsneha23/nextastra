from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.analyzers import pages
from backend.app.api.security import OWNER_COOKIE
from backend.app.config import Settings
from backend.app.main import create_app
from backend.tests.test_api import _docx, _new_session


def _settings(tmp_path: Path, **options: object) -> Settings:
    """Configure an isolated API with the requested security settings."""
    return Settings(
        database_url=f"sqlite:///{(tmp_path / 'security.db').as_posix()}",
        storage_dir=tmp_path / "uploads",
        **options,
    )


def test_owner_cannot_read_or_edit_another_browsers_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep sessions, metadata, messages, uploads, and downloads private."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    with TestClient(create_app(_settings(tmp_path))) as client:
        session = _new_session(client)
        base = f"/api/sessions/{session}"
        assert client.post(f"{base}/upload", files={"file": ("source.docx", _docx())}).status_code == 201
        saved = client.post(f"{base}/messages", json={"content": "Set p_1 to Secret"})
        assert saved.status_code == 200
        download = f"/api/artifacts/{saved.json()['artifact_id']}/download"
        assert client.get(download).status_code == 200
        owner = client.cookies.get(OWNER_COOKIE)
        client.cookies.clear()
        assert client.get("/api/sessions").json() == []
        other = _new_session(client)
        assert [item["id"] for item in client.get("/api/sessions").json()] == [other]
        for url in (base, f"{base}/messages", download):
            assert client.get(url).status_code == 404
        assert client.post(f"{base}/messages", json={"content": "Set p_1 to Other"}).status_code == 404
        assert client.post(f"{base}/upload", files={"file": ("other.docx", _docx())}).status_code == 404
        client.cookies.clear()
        client.cookies.set(OWNER_COOKIE, owner)
        assert client.get(download).status_code == 200
        assert "no-store" in client.get(download).headers["cache-control"]


def test_request_origin_and_cookie_attributes(tmp_path: Path) -> None:
    """Reject cross-origin mutations by default and allow only explicit origins."""
    with TestClient(create_app(_settings(
        tmp_path, secure_cookies=True, cors_origins=["https://frontend.example"],
    )), base_url="https://api.example") as client:
        assert client.post("/api/sessions", headers={"Origin": "https://elsewhere.example"}).status_code == 403
        created = client.post("/api/sessions", headers={"Origin": "https://frontend.example"})
        assert created.status_code == 201
        assert created.headers["access-control-allow-origin"] == "https://frontend.example"
        cookie = created.headers["set-cookie"].lower()
        assert all(attribute in cookie for attribute in ("httponly", "samesite=lax", "secure"))


def test_request_size_limits_include_streamed_http_bodies(tmp_path: Path) -> None:
    """Reject oversized requests before retaining their upload contents."""
    with TestClient(create_app(_settings(tmp_path, max_upload_bytes=4096))) as client:
        session = _new_session(client)
        url = f"/api/sessions/{session}/upload"
        assert client.post(url, files={"file": ("large.docx", b"x" * 100_000)}).status_code == 413

        def body():
            """Yield an oversized multipart envelope without a Content-Length."""
            yield b"--boundary\r\nContent-Disposition: form-data; name=\"file\"; filename=\"large.docx\"\r\n\r\n"
            yield b"x" * 100_000
            yield b"\r\n--boundary--\r\n"

        response = client.post(url, content=body(), headers={"Content-Type": "multipart/form-data; boundary=boundary"})
        assert response.status_code == 413
        assert not list((tmp_path / "uploads" / "files").iterdir())
