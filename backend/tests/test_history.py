import json
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Barrier

import pytest
from docx import Document
from fastapi.testclient import TestClient

from backend.app.agents.llm import LLMError
from backend.app.analyzers import pages
from backend.app.api.history import MAX_HISTORY_TURNS, MAX_REQUEST_CHARS
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.schemas.edit_plan import EditPlan, SetText
from backend.tests.test_api import _docx, _new_session


class ContextPlanner:
    """Produce a result only when the prior request is available for a follow-up."""

    def __init__(self) -> None:
        """Keep prompt snapshots in call order."""
        self.prompts: list[dict] = []

    def plan(self, system: str, prompt: str) -> EditPlan:
        """Resolve a follow-up reference from prior turns and otherwise echo the request."""
        payload = json.loads(prompt)
        self.prompts.append(payload)
        request = payload["request"]
        if request == "Reject this turn":
            raise LLMError("Deliberate failure")
        if request == "Use the previous wording":
            request = payload["history"][-1]["request"]
        return EditPlan(actions=[SetText(action="set_text", element_id="p_1", text=request)])


def _settings(tmp_path: Path) -> Settings:
    """Use isolated SQLite storage for conversation tests."""
    return Settings(database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}", storage_dir=tmp_path / "up")


def test_history_is_bounded_ordered_and_scoped_to_current_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exclude failed turns, other sessions, and turns on a replaced document."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    planner = ContextPlanner()
    with TestClient(create_app(_settings(tmp_path), llm=planner)) as client:
        session_ids = [_new_session(client), _new_session(client)]
        a, b = [f"/sessions/{item}" for item in session_ids]
        for path in (a, b):
            assert client.post(f"{path}/upload", files={"file": ("doc.docx", _docx())}).status_code == 201

        def send(path: str, content: str):
            """Submit a request to one selected session."""
            return client.post(f"{path}/messages", json={"content": content})

        assert send(b, "Private instruction").status_code == 200
        for i in range(MAX_HISTORY_TURNS + 2):
            assert send(a, f"Draft {i} " + "x" * 1000).status_code == 200
        assert send(a, "Reject this turn").status_code == 422
        response = send(a, "Use the previous wording")
        assert response.status_code == 200
        payload = planner.prompts[-1]
        history = payload["history"]
        assert [item["version"] for item in history] == list(range(3, MAX_HISTORY_TURNS + 3))
        assert all(len(item["request"]) <= MAX_REQUEST_CHARS for item in history)
        assert "Private instruction" not in str(history) and "Reject this turn" not in str(history)
        output = client.get(f"/artifacts/{response.json()['artifact_id']}/download")
        assert Document(BytesIO(output.content)).paragraphs[0].text.startswith(f"Draft {MAX_HISTORY_TURNS + 1}")
        assert "runs" not in payload["document"][0]
        assert client.post(f"{a}/upload", files={"file": ("fresh.docx", _docx("Fresh"))}).status_code == 201
        assert send(a, "New document turn").status_code == 200
        assert planner.prompts[-1]["history"] == []


def test_concurrent_turns_do_not_publish_two_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Return a conflict for the stale edit and publish only one version."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    barrier = Barrier(2)

    class ConcurrentPlanner(ContextPlanner):
        """Wait until both requests are planning against the same revision."""

        def plan(self, system: str, prompt: str) -> EditPlan:
            """Release both concurrent edits together."""
            barrier.wait(timeout=10)
            return super().plan(system, prompt)

    settings = _settings(tmp_path)
    with TestClient(create_app(settings, llm=ConcurrentPlanner())) as client:
        session_id = _new_session(client)
        base = f"/sessions/{session_id}"
        assert client.post(f"{base}/upload", files={"file": ("doc.docx", _docx())}).status_code == 201
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(
                lambda text: client.post(f"{base}/messages", json={"content": text}), ("First", "Second"),
            ))
        assert sorted(result.status_code for result in results) == [200, 409]
        assert len(client.get(f"{base}/messages").json()) == 2
        assert len(list((settings.storage_dir / "artifacts").glob("*.docx"))) == 1
