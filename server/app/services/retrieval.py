import logging
import re
from collections import defaultdict
from typing import Iterable

from qdrant_client import AsyncQdrantClient, models

from app.config import Settings
from app.schemas.retrieval import RetrievalResult, RetrievedChunk
from app.services.embeddings import EmbeddingService

logger = logging.getLogger(__name__)

_STOPWORDS = frozenset(
    {
        "the", "and", "for", "are", "but", "not", "you", "all", "can", "had",
        "her", "was", "one", "our", "out", "has", "have", "how", "what", "when",
        "where", "who", "why", "which", "with", "this", "that", "from", "they",
        "will", "would", "there", "their", "about", "into", "more", "than",
        "does", "did", "been", "being", "some", "such", "only", "very", "just",
        "policy", "policies", "company",
    }
)


class SearchUnavailableError(Exception):
    """Raised when the Qdrant vector store cannot be reached."""


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]{2,}", text.lower())
    return {t for t in tokens if t not in _STOPWORDS}


def has_strong_keyword_match(question: str, chunks: Iterable[RetrievedChunk]) -> bool:
    """Return True if any retrieved chunk has strong lexical overlap with the question."""
    query_terms = _tokenize(question)
    if not query_terms:
        return False

    min_required = 1 if len(query_terms) == 1 else max(2, int(len(query_terms) * 0.6 + 0.999))

    for chunk in chunks:
        chunk_terms = _tokenize(f"{chunk.title} {chunk.text}")
        overlap = len(query_terms & chunk_terms)
        if overlap >= min_required:
            return True
    return False


def reciprocal_rank_fusion(
    ranked_lists: list[list[str]],
    k: int = 60,
) -> list[tuple[str, float]]:
    """Compute Reciprocal Rank Fusion scores across multiple ranked ID lists."""
    scores: dict[str, float] = defaultdict(float)
    for ranked_ids in ranked_lists:
        for rank, item_id in enumerate(ranked_ids, start=1):
            scores[item_id] += 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)


def _points_to_chunks(points: list[models.ScoredPoint]) -> list[RetrievedChunk]:
    chunks: list[RetrievedChunk] = []
    for idx, pt in enumerate(points, start=1):
        payload = pt.payload or {}
        chunks.append(
            RetrievedChunk(
                citation_id=f"C{idx}",
                point_id=str(pt.id),
                document_id=str(payload.get("document_id", "")),
                title=str(payload.get("title", "")),
                page=int(payload.get("page", 1)),
                chunk_index=int(payload.get("chunk_index", 0)),
                text=str(payload.get("text", "")),
                score=float(pt.score),
            )
        )
    return chunks


class RetrievalService:
    """Hybrid dense + BM25 Qdrant retrieval with confidence gating and BM25 fallback."""

    def __init__(
        self,
        qdrant: AsyncQdrantClient,
        embedder: EmbeddingService,
        settings: Settings,
    ) -> None:
        self._qdrant = qdrant
        self._embedder = embedder
        self._settings = settings

    async def retrieve(self, question: str) -> RetrievalResult:
        """Retrieve relevant active chunks for `question`."""
        active_filter = models.Filter(
            must=[
                models.FieldCondition(
                    key="active",
                    match=models.MatchValue(value=True),
                )
            ]
        )

        bm25_vec = await self._embedder.embed_bm25_query(question)

        dense_vec: list[float] | None = None
        try:
            dense_vec = await self._embedder.embed_query(question)
        except Exception as exc:
            logger.warning("Dense query embedding failed; falling back to BM25 only: %s", exc)

        if dense_vec is not None:
            return await self._hybrid_search(question, dense_vec, bm25_vec, active_filter)

        return await self._bm25_only_search(question, bm25_vec, active_filter)

    async def _hybrid_search(
        self,
        question: str,
        dense_vec: list[float],
        bm25_vec: models.SparseVector,
        active_filter: models.Filter,
    ) -> RetrievalResult:
        try:
            hybrid_res = await self._qdrant.query_points(
                collection_name=self._settings.qdrant_collection,
                prefetch=[
                    models.Prefetch(
                        query=dense_vec,
                        using="dense",
                        filter=active_filter,
                        limit=self._settings.retrieval_prefetch_limit,
                    ),
                    models.Prefetch(
                        query=bm25_vec,
                        using="bm25",
                        filter=active_filter,
                        limit=self._settings.retrieval_prefetch_limit,
                    ),
                ],
                query=models.FusionQuery(fusion=models.Fusion.RRF),
                limit=self._settings.retrieval_top_k,
                with_payload=True,
            )

            dense_only_res = await self._qdrant.query_points(
                collection_name=self._settings.qdrant_collection,
                query=dense_vec,
                using="dense",
                query_filter=active_filter,
                limit=1,
                with_payload=False,
            )
        except Exception as exc:
            logger.exception("Qdrant hybrid query failed: %s", exc)
            raise SearchUnavailableError("Search is temporarily unavailable") from exc

        chunks = _points_to_chunks(hybrid_res.points)
        top_dense_score = float(dense_only_res.points[0].score) if dense_only_res.points else 0.0
        strong_kw = has_strong_keyword_match(question, chunks)
        sufficient = bool(chunks) and (
            top_dense_score >= self._settings.min_score or strong_kw
        )

        return RetrievalResult(
            chunks=chunks,
            top_dense_score=top_dense_score,
            strong_keyword_match=strong_kw,
            sufficient_evidence=sufficient,
            mode="hybrid",
        )

    async def _bm25_only_search(
        self,
        question: str,
        bm25_vec: models.SparseVector,
        active_filter: models.Filter,
    ) -> RetrievalResult:
        try:
            bm25_res = await self._qdrant.query_points(
                collection_name=self._settings.qdrant_collection,
                query=bm25_vec,
                using="bm25",
                query_filter=active_filter,
                limit=self._settings.retrieval_top_k,
                with_payload=True,
            )
        except Exception as exc:
            logger.exception("Qdrant BM25 query failed: %s", exc)
            raise SearchUnavailableError("Search is temporarily unavailable") from exc

        chunks = _points_to_chunks(bm25_res.points)
        strong_kw = has_strong_keyword_match(question, chunks)
        sufficient = bool(chunks) and strong_kw

        return RetrievalResult(
            chunks=chunks,
            top_dense_score=0.0,
            strong_keyword_match=strong_kw,
            sufficient_evidence=sufficient,
            mode="bm25_only",
        )
