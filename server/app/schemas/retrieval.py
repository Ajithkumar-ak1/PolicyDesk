from typing import Literal

from pydantic import BaseModel


class RetrievedChunk(BaseModel):
    """A single chunk returned from hybrid or BM25-fallback retrieval."""

    citation_id: str
    point_id: str
    document_id: str
    title: str
    page: int
    chunk_index: int
    text: str
    score: float


class RetrievalResult(BaseModel):
    """Result of hybrid search + confidence gate."""

    chunks: list[RetrievedChunk]
    top_dense_score: float
    strong_keyword_match: bool
    sufficient_evidence: bool
    mode: Literal["hybrid", "bm25_only"]
