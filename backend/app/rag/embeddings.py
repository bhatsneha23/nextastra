import math
import re
from collections.abc import Sequence
from hashlib import blake2b
from typing import Protocol

from openai import OpenAI, OpenAIError

VECTOR_DIMENSION = 512
TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


class ResearchError(ValueError):
    """Research could not be completed with the configured services."""


class EmbeddingModel(Protocol):
    """Encode a batch of texts in a shared vector space."""

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one normalized vector per input string."""
        ...


def _normalize(vector: list[float]) -> list[float]:
    """Normalize a vector for cosine comparison."""
    norm = math.hypot(*vector) or 1.0
    return [value / norm for value in vector]


class HashedEmbeddings:
    """Compute deterministic local vectors without an embedding service."""

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Encode normalized bag-of-words vectors."""
        vectors = []
        for text in texts:
            counts = [0.0] * VECTOR_DIMENSION
            for token in TOKEN.findall(text.casefold()):
                bucket = int.from_bytes(blake2b(token.encode("utf-8"), digest_size=4).digest(), "big")
                counts[bucket % VECTOR_DIMENSION] += 1
            vectors.append(_normalize(counts))
        return vectors


class OpenAIEmbeddings:
    """Use OpenAI semantic embeddings when explicitly enabled."""

    def __init__(self, api_key: str, model: str) -> None:
        """Configure a bounded embedding client."""
        self.client = OpenAI(api_key=api_key, timeout=20, max_retries=0)
        self.model = model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed text in batches and preserve input order."""
        vectors = []
        try:
            for offset in range(0, len(texts), 64):
                batch = list(texts[offset:offset + 64])
                result = self.client.embeddings.create(
                    model=self.model, input=batch, dimensions=VECTOR_DIMENSION,
                )
                items = sorted(result.data, key=lambda item: item.index)
                if [item.index for item in items] != list(range(len(batch))) or any(
                    len(item.embedding) != VECTOR_DIMENSION
                    or not all(math.isfinite(value) for value in item.embedding)
                    for item in items
                ):
                    raise ResearchError("The embedding provider returned invalid vectors")
                vectors.extend(_normalize(item.embedding) for item in items)
        except OpenAIError as exc:
            raise ResearchError(f"Embedding request failed ({type(exc).__name__})") from exc
        return vectors
