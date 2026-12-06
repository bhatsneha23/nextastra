import json
from pathlib import Path

import pytest
from docx import Document

from backend.app.agents.llm import FakeLLM
from backend.app.agents.workflow import build_workflow
from backend.app.analyzers import pages
from backend.app.analyzers.docx import load_docx
from backend.app.rag.research import build_research, chunk_document
from backend.app.rag.retrieval import FakeWebSearch, InMemoryVectorStore, SearchResult
from backend.app.schemas.edit_plan import EditPlan


class CitationLLM(FakeLLM):
    """Use the scripted result or cite the first available web passage."""

    def plan(self, system: str, prompt: str) -> EditPlan:
        """Generate a local plan citing the web fixture when research is requested."""
        snippets = json.loads(prompt)["research"]
        if not snippets:
            return super().plan(system, prompt)
        web = next(item for item in snippets if item.get("url"))
        return EditPlan.model_validate({"actions": [{
            "action": "set_text", "element_id": "p_1", "text": f"Venus is hotter than Mercury [{web['id']}]",
        }]})


@pytest.fixture
def research_doc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a document ending with a table after the paragraph to edit."""
    monkeypatch.setattr(pages.shutil, "which", lambda _: None)
    path = tmp_path / "planets.docx"
    document = Document()
    document.add_paragraph("Planet temperatures")
    document.add_table(rows=1, cols=1).cell(0, 0).text = "Existing table"
    document.save(path)
    return path


def test_research_cites_fixtures_and_adds_sources_after_last_table(research_doc: Path, tmp_path: Path) -> None:
    """Pass retrieval evidence to the planner and append only the cited source."""
    output = tmp_path / "edited.docx"
    research = build_research(InMemoryVectorStore(), FakeWebSearch([
        SearchResult("Planet temperatures", "https://example.com/planets", "Venus is hotter than Mercury."),
        SearchResult("Another result", "https://example.com/other", "Unrelated details"),
    ]))
    result = build_workflow(CitationLLM(), research).invoke({
        "file_path": research_doc, "output_path": output,
        "user_request": "Research Venus temperatures and add a Sources paragraph",
    })
    assert result["errors"] == []
    assert len(result["citations"]) == 1
    citation = result["citations"][0]
    assert citation["url"] == "https://example.com/planets"
    assert any(
        snippet.get("filename") == "planets.docx" and snippet.get("element_id") == "t_1"
        for snippet in result["research_text"]
    )
    edited = Document(output)
    assert f"[{citation['id']}]" in edited.paragraphs[0].text
    assert edited.paragraphs[1].text.startswith("Sources\n")
    assert "https://example.com/planets" in edited.paragraphs[1].text
    assert [node.tag.split("}")[-1] for node in edited.element.body] == ["p", "tbl", "p", "sectPr"]


def test_research_retries_invented_citations(research_doc: Path, tmp_path: Path) -> None:
    """Reject fabricated citation IDs and stop after two retries."""
    output = tmp_path / "edited.docx"
    research = build_research(InMemoryVectorStore(), FakeWebSearch())
    llm = FakeLLM([{"actions": [{
        "action": "set_text", "element_id": "p_1", "text": "Made-up fact [C999]",
    }]}])
    result = build_workflow(llm, research).invoke({
        "file_path": research_doc, "output_path": output,
        "user_request": "Add facts about planets",
    })
    assert result["retry_count"] == 2
    assert result["errors"] == ["Unknown citation IDs: C999"]
    assert not output.exists()


def test_plain_edit_skips_research_and_chunking_retains_provenance(research_doc: Path, tmp_path: Path) -> None:
    """Use the document source IDs without searching for a simple correction."""
    def unexpected_research(state: dict) -> dict:
        """Fail if a plain edit invokes research."""
        pytest.fail("Research should not run for a plain edit")

    _, blueprint, _ = load_docx(research_doc)
    chunks = chunk_document(blueprint, "original.docx")
    assert {chunk.element_id for chunk in chunks} == {"p_1", "t_1"}
    assert all(chunk.filename == "original.docx" for chunk in chunks)
    result = build_workflow(FakeLLM(), unexpected_research).invoke({
        "file_path": research_doc, "output_path": tmp_path / "edited.docx",
        "user_request": "Replace the word facts with details",
    })
    assert result["errors"] == [] and result["citations"] == []


def test_research_error_stops_without_editing(research_doc: Path, tmp_path: Path) -> None:
    """Surface a provider failure without planning or creating an artifact."""
    from backend.app.rag.retrieval import ResearchError, SearchResult

    class FailedSearch:
        """Simulate an unavailable provider."""

        def search(self, query: str) -> list[SearchResult]:
            """Raise a clear provider error."""
            raise ResearchError("Search provider is unavailable")

    output = tmp_path / "edited.docx"
    result = build_workflow(
        FakeLLM(), build_research(InMemoryVectorStore(), FailedSearch()),
    ).invoke({
        "file_path": research_doc, "output_path": output, "user_request": "Research Venus",
    })
    assert result["errors"] == ["Search provider is unavailable"]
    assert result["citations"] == [] and not output.exists()


def test_retrieval_uses_injected_embeddings() -> None:
    """Rank a semantic match above a literal match using a fake embedding space."""
    from collections.abc import Sequence

    from backend.app.rag.retrieval import Chunk

    class FixtureEmbeddings:
        """Simulate an embedding model without any network calls."""

        def embed(self, texts: Sequence[str]) -> list[list[float]]:
            """Place the query and semantically related phrase together."""
            return [[1.0, 0.0] if text in {"cars", "automobiles"} else [0.0, 1.0] for text in texts]

    chunks = [Chunk("toy cars", "Literal"), Chunk("automobiles", "Semantic")]
    assert InMemoryVectorStore(FixtureEmbeddings()).retrieve(chunks, "cars", 1) == [chunks[1]]


def test_research_without_sources_is_reported(tmp_path: Path) -> None:
    """Avoid creating an artifact if a requested search has no sources."""
    source = tmp_path / "empty.docx"
    Document().save(source)
    output = tmp_path / "output.docx"
    result = build_workflow(
        FakeLLM(), build_research(InMemoryVectorStore(), FakeWebSearch()),
    ).invoke({"file_path": source, "output_path": output, "user_request": "Add facts about planets"})
    assert result["errors"] == ["Research returned no source material"]
    assert not output.exists()
