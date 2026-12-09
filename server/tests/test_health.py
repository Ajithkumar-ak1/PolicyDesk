from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from qdrant_client import models

from app.main import create_app
from app.scripts.init_qdrant import ensure_qdrant_collection


def test_health_ok_when_dependencies_connected() -> None:
    """Health endpoint returns status='ok' when MongoDB and Qdrant are reachable."""
    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
        patch("app.main.db_manager.ping_mongo", new=AsyncMock(return_value=(True, None))),
        patch(
            "app.main.db_manager.ping_qdrant",
            new=AsyncMock(return_value=(True, True, None)),
        ),
    ):
        app = create_app()
        with TestClient(app) as client:
            response = client.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["mongodb"] == {"connected": True, "error": None}
    assert data["qdrant"] == {
        "connected": True,
        "collection_exists": True,
        "error": None,
    }


def test_health_degraded_when_dependency_unconfigured() -> None:
    """Health endpoint returns status='degraded' when a dependency fails."""
    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
        patch(
            "app.main.db_manager.ping_mongo",
            new=AsyncMock(return_value=(False, "MONGODB_URI is not configured")),
        ),
        patch(
            "app.main.db_manager.ping_qdrant",
            new=AsyncMock(return_value=(True, False, None)),
        ),
    ):
        app = create_app()
        with TestClient(app) as client:
            response = client.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "degraded"
    assert data["mongodb"]["connected"] is False
    assert data["qdrant"]["connected"] is True
    assert data["qdrant"]["collection_exists"] is False


@pytest.mark.asyncio
async def test_ensure_qdrant_collection_creates_when_missing() -> None:
    """Idempotent Qdrant setup creates collection with dense + bm25 and payload indexes."""
    mock_client = MagicMock()
    mock_client.collection_exists = AsyncMock(return_value=False)
    mock_client.create_collection = AsyncMock()
    mock_client.create_payload_index = AsyncMock()

    created = await ensure_qdrant_collection(mock_client, "policy_chunks", 768)

    assert created is True
    mock_client.create_collection.assert_awaited_once()
    call_kwargs = mock_client.create_collection.call_args.kwargs
    assert call_kwargs["collection_name"] == "policy_chunks"
    assert call_kwargs["vectors_config"]["dense"].size == 768
    assert call_kwargs["vectors_config"]["dense"].distance == models.Distance.COSINE
    assert call_kwargs["sparse_vectors_config"]["bm25"].modifier == models.Modifier.IDF
    assert mock_client.create_payload_index.await_count == 2


@pytest.mark.asyncio
async def test_ensure_qdrant_collection_skips_create_when_exists() -> None:
    """Idempotent Qdrant setup does not recreate an existing collection."""
    mock_client = MagicMock()
    mock_client.collection_exists = AsyncMock(return_value=True)
    mock_client.create_collection = AsyncMock()
    mock_client.create_payload_index = AsyncMock()

    created = await ensure_qdrant_collection(mock_client, "policy_chunks", 768)

    assert created is False
    mock_client.create_collection.assert_not_awaited()
    assert mock_client.create_payload_index.await_count == 2
