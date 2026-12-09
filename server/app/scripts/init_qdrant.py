import asyncio
import logging

from qdrant_client import AsyncQdrantClient, models

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


async def ensure_qdrant_collection(
    client: AsyncQdrantClient,
    collection_name: str,
    embed_dim: int,
) -> bool:
    """Idempotently create the Qdrant collection and payload indexes.

    Returns True if created, False if it already existed.
    """
    exists = await client.collection_exists(collection_name=collection_name)
    created = False

    if not exists:
        await client.create_collection(
            collection_name=collection_name,
            vectors_config={
                "dense": models.VectorParams(
                    size=embed_dim,
                    distance=models.Distance.COSINE,
                )
            },
            sparse_vectors_config={
                "bm25": models.SparseVectorParams(
                    modifier=models.Modifier.IDF,
                )
            },
        )
        created = True
        logger.info("Created Qdrant collection '%s' (dim=%d)", collection_name, embed_dim)

    await client.create_payload_index(
        collection_name=collection_name,
        field_name="active",
        field_schema=models.PayloadSchemaType.BOOL,
    )
    await client.create_payload_index(
        collection_name=collection_name,
        field_name="document_id",
        field_schema=models.PayloadSchemaType.KEYWORD,
    )
    return created


async def run_init(settings: Settings | None = None) -> None:
    """Connect to Qdrant and ensure the policy_chunks collection exists."""
    cfg = settings or get_settings()
    if not cfg.qdrant_url:
        raise ValueError("QDRANT_URL is not configured")

    client = AsyncQdrantClient(
        url=cfg.qdrant_url,
        api_key=cfg.qdrant_api_key or None,
        timeout=10.0,
    )
    try:
        created = await ensure_qdrant_collection(
            client=client,
            collection_name=cfg.qdrant_collection,
            embed_dim=cfg.embed_dim,
        )
        state = "created" if created else "already exists"
        print(f"Qdrant collection '{cfg.qdrant_collection}' {state} and indexes verified.")
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(run_init())
