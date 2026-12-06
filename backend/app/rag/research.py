from pathlib import Path
from textwrap import wrap

from backend.app.agents.workflow import Citation, ResearchNode, WorkflowState
from backend.app.config import Settings
from backend.app.rag.retrieval import (
    Chunk, FakeWebSearch, InMemoryVectorStore, PineconeVectorStore, ResearchError,
    TavilyWebSearch, VectorStore, WebSearch,
)
from backend.app.schemas.blueprint import Blueprint


def chunk_document(blueprint: Blueprint, filename: str) -> list[Chunk]:
    """Chunk document text while retaining its filename and Word element ID."""
    items = {element.id: getattr(element, "text", "") for element in blueprint.elements}
    for section in blueprint.sections:
        for story in (*section.headers.values(), *section.footers.values()):
            items.update({item.id: item.text for item in (*story.paragraphs, *story.textboxes)})
    return [
        Chunk(text=part, title=filename, filename=filename, element_id=element_id)
        for element_id, text in items.items()
        for part in wrap(" ".join(text.split()), width=700)
    ]


def build_research(vector_store: VectorStore, web_search: WebSearch) -> ResearchNode:
    """Build a graph node that retrieves document and web evidence."""
    def research(state: WorkflowState) -> WorkflowState:
        """Assign stable citation IDs to the passages supplied to the planner."""
        filename = state.get("source_filename") or Path(state["file_path"]).name
        local = chunk_document(state["blueprint"], filename)
        query = state["user_request"]
        try:
            web = [
                Chunk(text=part, title=result.title, url=result.url)
                for result in web_search.search(query)
                for part in wrap(" ".join(result.text.split()), width=700)
            ]
            passages = vector_store.retrieve([*web, *local], query, limit=8)
        except ResearchError as exc:
            return {"errors": [str(exc)]}

        citations: dict[tuple[str | None, ...], Citation] = {}
        excerpts = []
        for passage in passages:
            key = (passage.url, passage.filename, passage.element_id)
            if key not in citations:
                citation: Citation = {"id": f"C{len(citations) + 1}", "title": passage.title}
                if passage.url:
                    citation["url"] = passage.url
                if passage.filename and passage.element_id:
                    citation["filename"] = passage.filename
                    citation["element_id"] = passage.element_id
                citations[key] = citation
            citation = citations[key]
            excerpts.append({
                **citation, "text": passage.text,
            })
        return {"available_citations": list(citations.values()), "research_text": excerpts, "researched": True}

    return research


def create_research(settings: Settings) -> ResearchNode:
    """Choose opt-in network providers or the local, keyless defaults."""
    vector: VectorStore = InMemoryVectorStore()
    search: WebSearch = FakeWebSearch()
    if settings.pinecone_index_host and settings.pinecone_api_key:
        vector = PineconeVectorStore(settings.pinecone_index_host, settings.pinecone_api_key.get_secret_value())
    if settings.tavily_api_key:
        search = TavilyWebSearch(settings.tavily_api_key.get_secret_value())
    return build_research(vector, search)
