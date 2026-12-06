import json
import math
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from hashlib import blake2b
from time import sleep
from typing import Protocol
from uuid import uuid4

import httpx

VECTOR_DIMENSION = 512
TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


class ResearchError(ValueError):
    """Research could not be completed with the configured services."""


@dataclass(frozen=True)
class Chunk:
    """A document or web excerpt with a traceable source."""

    text: str
    title: str
    url: str | None = None
    filename: str | None = None
    element_id: str | None = None


@dataclass(frozen=True)
class SearchResult:
    """A passage supplied by a web search provider."""

    title: str
    url: str
    text: str


class VectorStore(Protocol):
    """Rank a request-scoped collection of chunks."""

    def retrieve(self, chunks: Sequence[Chunk], query: str, limit: int) -> list[Chunk]:
        """Retrieve the passages closest to a query."""
        ...


class WebSearch(Protocol):
    """Find articles or excerpts related to a research request."""

    def search(self, query: str) -> list[SearchResult]:
        """Search for relevant passages."""
        ...


def _vector(text: str) -> list[float]:
    """Create a normalized, deterministic bag-of-words vector."""
    counts = [0.0] * VECTOR_DIMENSION
    for token in TOKEN.findall(text.casefold()):
        bucket = int.from_bytes(blake2b(token.encode("utf-8"), digest_size=4).digest(), "big")
        counts[bucket % VECTOR_DIMENSION] += 1
    norm = math.sqrt(sum(value * value for value in counts)) or 1.0
    return [value / norm for value in counts]


class InMemoryVectorStore:
    """Rank request-local chunks by cosine similarity."""

    def retrieve(self, chunks: Sequence[Chunk], query: str, limit: int) -> list[Chunk]:
        """Return a bounded list of the most relevant passages."""
        query_vector = _vector(query)

        def score(chunk: Chunk) -> float:
            """Compare a passage with the request vector."""
            return sum(a * b for a, b in zip(query_vector, _vector(chunk.text)))

        return sorted(chunks, key=score, reverse=True)[:limit]


class FakeWebSearch:
    """Return supplied fixtures without network calls."""

    def __init__(self, results: Sequence[SearchResult] = ()) -> None:
        """Configure optional local search results."""
        self.results = list(results)

    def search(self, query: str) -> list[SearchResult]:
        """Return the configured search results."""
        return list(self.results)


class TavilyWebSearch:
    """Search the web using Tavily's JSON API."""

    def __init__(self, api_key: str) -> None:
        """Configure the Tavily API key."""
        self.api_key = api_key

    def search(self, query: str) -> list[SearchResult]:
        """Return up to five Tavily excerpts with their URLs and titles."""
        try:
            response = httpx.post(
                "https://api.tavily.com/search", headers={"Authorization": f"Bearer {self.api_key}"},
                json={"query": query, "max_results": 5, "search_depth": "basic"}, timeout=15,
            )
            response.raise_for_status()
            return [
                SearchResult(title=item["title"], url=item["url"], text=item["content"])
                for item in response.json()["results"]
            ]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise ResearchError(f"Tavily search failed ({type(exc).__name__})") from exc


class PineconeVectorStore:
    """Use a dedicated namespace on a configured Pinecone index for each query."""

    def __init__(self, host: str, api_key: str) -> None:
        """Configure a trusted HTTPS index origin and its API key."""
        url = httpx.URL(host if "://" in host else f"https://{host}")
        if url.scheme != "https" or not url.host or url.path != "/" or url.query or url.userinfo:
            raise ResearchError("PINECONE_INDEX_HOST must be an HTTPS index hostname")
        self.host = str(url).rstrip("/")
        self.headers = {"Api-Key": api_key, "X-Pinecone-API-Version": "2025-01"}

    def retrieve(self, chunks: Sequence[Chunk], query: str, limit: int) -> list[Chunk]:
        """Upsert hashed vectors, retrieve matches, and clean up the namespace."""
        if not chunks or limit <= 0:
            return []
        namespace = f"nextastra-{uuid4().hex}"
        vectors = [
            {"id": str(i), "values": _vector(chunk.text),
             "metadata": {"chunk": json.dumps(asdict(chunk), ensure_ascii=False)}}
            for i, chunk in enumerate(chunks)
        ]
        query_vector = _vector(query)
        try:
            with httpx.Client(base_url=self.host, headers=self.headers, timeout=15) as client:
                try:
                    for offset in range(0, len(vectors), 100):
                        response = client.post(
                            "/vectors/upsert", json={"namespace": namespace, "vectors": vectors[offset:offset + 100]},
                        )
                        response.raise_for_status()
                    for delay in (0, 0.5, 1.0):
                        sleep(delay)
                        response = client.post("/query", json={
                            "namespace": namespace, "vector": query_vector, "topK": limit,
                            "includeMetadata": True,
                        })
                        response.raise_for_status()
                        matches = response.json()["matches"]
                        if matches:
                            return [Chunk(**json.loads(match["metadata"]["chunk"])) for match in matches]
                    raise ResearchError("Pinecone returned no matches after indexing")
                finally:
                    response = client.post("/vectors/delete", json={"namespace": namespace, "deleteAll": True})
                    if response.status_code != 404:
                        response.raise_for_status()
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            if isinstance(exc, ResearchError):
                raise
            raise ResearchError(f"Pinecone retrieval failed ({type(exc).__name__})") from exc
