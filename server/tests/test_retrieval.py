from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from qdrant_client import models

from app.config import Settings
from app.schemas.retrieval import RetrievedChunk
from app.services.retrieval import (
    RetrievalService,
    SearchUnavailableError,
    has_strong_keyword_match,
    reciprocal_rank_fusion,
)


def _settings(min_score: float = 0.40) -> Settings:
    return Settings(
        QDRANT_COLLECTION="policy_chunks",
        MIN_SCORE=min_score,
        RETRIEVAL_PREFETCH_LIMIT=8,
        RETRIEVAL_TOP_K=5,
    )


def _scored_point(
    pid: str,
    score: float,
    page: int = 1,
    text: str = "Employees receive 20 days of paid annual leave.",
    title: str = "Leave Policy",
    doc_id: str = "doc-1",
) -> models.ScoredPoint:
    return models.ScoredPoint(
        id=pid,
        version=1,
        score=score,
        payload={
            "document_id": doc_id,
            "title": title,
            "page": page,
            "chunk_index": 0,
            "text": text,
            "active": True,
        },
    )


def test_reciprocal_rank_fusion_combines_ranks() -> None:
    dense = ["p1", "p2", "p3"]
    bm25 = ["p2", "p4", "p1"]
    fused = reciprocal_rank_fusion([dense, bm25], k=60)

    ids = [item_id for item_id, _ in fused]
    # p2 is rank 2 + rank 1, p1 is rank 1 + rank 3 -> both beat p3 and p4
    assert set(ids[:2]) == {"p1", "p2"}
    assert fused[0][1] > fused[-1][1]


def test_has_strong_keyword_match() -> None:
    chunk = RetrievedChunk(
        citation_id="C1",
        point_id="p1",
        document_id="d1",
        title="Travel Expense Policy",
        page=4,
        chunk_index=0,
        text="Submit Form W-9 and hotel receipts within 14 business days.",
        score=0.5,
    )
    assert has_strong_keyword_match("How do I submit Form W-9 receipts?", [chunk]) is True
    assert has_strong_keyword_match("What is the dental insurance deductible?", [chunk]) is False


@pytest.mark.asyncio
async def test_hybrid_retrieval_sufficient_evidence() -> None:
    qdrant = MagicMock()
    hybrid_resp = SimpleNamespace(points=[_scored_point("pt-1", 0.032, page=3)])
    dense_resp = SimpleNamespace(points=[_scored_point("pt-1", 0.72, page=3)])
    qdrant.query_points = AsyncMock(side_effect=[hybrid_resp, dense_resp])

    embedder = MagicMock()
    embedder.embed_bm25_query = AsyncMock(
        return_value=models.SparseVector(indices=[1, 2], values=[1.0, 0.8])
    )
    embedder.embed_query = AsyncMock(return_value=[0.1] * 768)

    service = RetrievalService(qdrant=qdrant, embedder=embedder, settings=_settings(0.40))
    res = await service.retrieve("How many annual leave days do employees get?")

    assert res.mode == "hybrid"
    assert res.sufficient_evidence is True
    assert res.top_dense_score == pytest.approx(0.72)
    assert len(res.chunks) == 1
    assert res.chunks[0].citation_id == "C1"
    assert res.chunks[0].page == 3
    assert qdrant.query_points.await_count == 2

    # Verify active=true filter and prefetch limits (8 dense, 8 bm25, limit 5)
    first_call = qdrant.query_points.call_args_list[0].kwargs
    assert first_call["limit"] == 5
    assert len(first_call["prefetch"]) == 2
    assert first_call["prefetch"][0].limit == 8
    assert first_call["prefetch"][0].filter.must[0].key == "active"
    assert first_call["prefetch"][0].filter.must[0].match.value is True


@pytest.mark.asyncio
async def test_hybrid_retrieval_low_score_and_no_keyword_match() -> None:
    qdrant = MagicMock()
    hybrid_resp = SimpleNamespace(
        points=[_scored_point("pt-1", 0.01, page=1, text="Office hours are 9am to 5pm.")]
    )
    dense_resp = SimpleNamespace(points=[_scored_point("pt-1", 0.22, page=1)])
    qdrant.query_points = AsyncMock(side_effect=[hybrid_resp, dense_resp])

    embedder = MagicMock()
    embedder.embed_bm25_query = AsyncMock(
        return_value=models.SparseVector(indices=[1], values=[1.0])
    )
    embedder.embed_query = AsyncMock(return_value=[0.1] * 768)

    service = RetrievalService(qdrant=qdrant, embedder=embedder, settings=_settings(0.40))
    res = await service.retrieve("What is the CEO's personal phone number?")

    assert res.mode == "hybrid"
    assert res.top_dense_score == pytest.approx(0.22)
    assert res.strong_keyword_match is False
    assert res.sufficient_evidence is False


@pytest.mark.asyncio
async def test_embedding_failure_falls_back_to_bm25_only() -> None:
    qdrant = MagicMock()
    bm25_resp = SimpleNamespace(
        points=[
            _scored_point(
                "pt-1",
                5.4,
                page=2,
                text="Parental leave provides 16 weeks of paid time off.",
            )
        ]
    )
    qdrant.query_points = AsyncMock(return_value=bm25_resp)

    embedder = MagicMock()
    embedder.embed_bm25_query = AsyncMock(
        return_value=models.SparseVector(indices=[3, 7], values=[1.2, 0.9])
    )
    embedder.embed_query = AsyncMock(side_effect=RuntimeError("Gemini 503"))

    service = RetrievalService(qdrant=qdrant, embedder=embedder, settings=_settings(0.40))
    res = await service.retrieve("How many weeks of parental leave are provided?")

    assert res.mode == "bm25_only"
    assert res.strong_keyword_match is True
    assert res.sufficient_evidence is True
    assert len(res.chunks) == 1
    assert res.chunks[0].page == 2


@pytest.mark.asyncio
async def test_qdrant_failure_raises_search_unavailable() -> None:
    qdrant = MagicMock()
    qdrant.query_points = AsyncMock(side_effect=ConnectionError("Qdrant unreachable"))

    embedder = MagicMock()
    embedder.embed_bm25_query = AsyncMock(
        return_value=models.SparseVector(indices=[1], values=[1.0])
    )
    embedder.embed_query = AsyncMock(return_value=[0.1] * 768)

    service = RetrievalService(qdrant=qdrant, embedder=embedder, settings=_settings(0.40))
    with pytest.raises(SearchUnavailableError):
        await service.retrieve("What is the leave policy?")
