import json
from pathlib import Path

import pytest
from docx import Document

from backend.app.agents.llm import FakeLLM
from backend.app.agents.workflow import build_workflow
from backend.app.analyzers import pages
from backend.app.handlers.registry import get_handler
from backend.app.schemas.edit_plan import EditPlan


@pytest.fixture
def source_doc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Generate a small source document without invoking optional rendering."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    path = tmp_path / "input.docx"
    document = Document()
    document.add_paragraph("Before")
    document.save(path)
    return path


class RecordingLLM(FakeLLM):
    """Keep copies of the compact planning payloads for assertions."""

    def __init__(self, plans: list[object]) -> None:
        """Collect payloads in call order."""
        super().__init__(plans)
        self.payloads: list[dict] = []

    def plan(self, system: str, prompt: str) -> EditPlan:
        """Capture the planner input before returning a scripted plan."""
        self.payloads.append(json.loads(prompt))
        return super().plan(system, prompt)


def _plan(target: str = "p_1") -> dict:
    """Create a simple scripted replacement."""
    return {"actions": [{"action": "set_text", "element_id": target, "text": "After"}]}


def test_workflow_edits_copy_and_sends_compact_view(source_doc: Path, tmp_path: Path) -> None:
    """Run all workflow stages and keep the original bytes intact."""
    original = source_doc.read_bytes()
    output = tmp_path / "output.docx"
    llm = RecordingLLM([_plan()])
    result = build_workflow(llm).invoke({
        "file_path": source_doc, "output_path": output, "user_request": "Set the first paragraph to After",
    })
    assert result["errors"] == []
    assert result["retry_count"] == 0
    assert Document(output).paragraphs[0].text == "After"
    assert source_doc.read_bytes() == original
    document = llm.payloads[0]["document"]
    assert document[0]["id"] == "p_1"
    assert "runs" not in document[0]
    assert "blueprint" not in llm.payloads[0]


def test_workflow_expands_only_explicitly_targeted_paragraphs(source_doc: Path, tmp_path: Path) -> None:
    """Give the planner full bounded text for named targets, not the full blueprint."""
    document = Document(source_doc)
    document.paragraphs[0].text = "Target paragraph. " * 80
    document.add_paragraph("Other paragraph. " * 80)
    document.save(source_doc)
    output = tmp_path / "output.docx"
    llm = RecordingLLM([_plan()])

    result = build_workflow(llm).invoke({
        "file_path": source_doc, "output_path": output,
        "user_request": "Rewrite p_1 in clearer language",
    })

    assert result["errors"] == []
    document_view = llm.payloads[0]["document"]
    assert len(document_view[0]["text"]) > 120
    assert "text_truncated" not in document_view[0]
    assert len(document_view[1]["text"]) == 120
    assert document_view[1]["text_truncated"] is True
    assert "blueprint" not in llm.payloads[0]


def test_workflow_retries_with_json_and_validation_feedback(source_doc: Path, tmp_path: Path) -> None:
    """Retry malformed JSON and invalid target IDs before applying a good plan."""
    llm = RecordingLLM(["{broken", _plan("p_99"), _plan()])
    output = tmp_path / "output.docx"
    result = build_workflow(llm).invoke({
        "file_path": source_doc, "output_path": output, "user_request": "Change the first paragraph",
    })
    assert result["errors"] == [] and result["retry_count"] == 2
    assert "Invalid edit-plan JSON" in llm.payloads[1]["errors"][0]
    assert "p_99" in llm.payloads[2]["errors"][0]
    assert output.is_file()


def test_workflow_exhausts_retries_without_creating_output(source_doc: Path, tmp_path: Path) -> None:
    """Return the last validation errors after three attempts."""
    output = tmp_path / "output.docx"
    llm = RecordingLLM([_plan("p_99")])
    result = build_workflow(llm).invoke({
        "file_path": source_doc, "output_path": output, "user_request": "Make an edit",
    })
    assert len(llm.payloads) == 3
    assert result["retry_count"] == 2 and "p_99" in result["errors"][0]
    assert not output.exists()


def test_workflow_does_not_publish_invalid_output(
    source_doc: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Return post-save validation failures and discard the failed version."""
    handler = get_handler(source_doc)
    monkeypatch.setattr(handler, "validate_output", lambda *args: ["Output failed validation"])
    output = tmp_path / "output.docx"
    result = build_workflow(FakeLLM([_plan()])).invoke({
        "file_path": source_doc, "output_path": output, "user_request": "Change paragraph one",
    })
    assert result["errors"] == ["Output failed validation"]
    assert not output.exists()
