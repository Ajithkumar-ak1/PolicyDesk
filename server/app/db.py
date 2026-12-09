from typing import Optional

from fastapi import HTTPException, status
from gridfs.asynchronous import AsyncGridFSBucket
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.asynchronous.mongo_client import AsyncMongoClient
from qdrant_client import AsyncQdrantClient

from app.config import Settings, get_settings


class DatabaseManager:
    """Manages async MongoDB, GridFS, and Qdrant client lifecycles."""

    def __init__(self) -> None:
        self.mongo_client: Optional[AsyncMongoClient] = None
        self.db: Optional[AsyncDatabase] = None
        self.gridfs_bucket: Optional[AsyncGridFSBucket] = None
        self.qdrant_client: Optional[AsyncQdrantClient] = None

    async def connect(self, settings: Optional[Settings] = None) -> None:
        """Initialize database and vector store clients."""
        cfg = settings or get_settings()

        if cfg.mongodb_uri:
            self.mongo_client = AsyncMongoClient(
                cfg.mongodb_uri,
                serverSelectionTimeoutMS=15000,
                connectTimeoutMS=10000,
            )
            self.db = self.mongo_client[cfg.db_name]
            self.gridfs_bucket = AsyncGridFSBucket(self.db)

        if cfg.qdrant_url:
            self.qdrant_client = AsyncQdrantClient(
                url=cfg.qdrant_url,
                api_key=cfg.qdrant_api_key or None,
                timeout=5.0,
            )

    async def close(self) -> None:
        """Close open database and vector store connections."""
        if self.mongo_client is not None:
            await self.mongo_client.close()
            self.mongo_client = None
            self.db = None
            self.gridfs_bucket = None

        if self.qdrant_client is not None:
            await self.qdrant_client.close()
            self.qdrant_client = None

    async def ensure_indexes(self) -> None:
        """Create required MongoDB indexes idempotently."""
        if self.db is None:
            return
        await self.db["users"].create_index("email", unique=True)
        await self.db["users"].create_index("role_id")
        await self.db["roles"].create_index("name", unique=True)
        await self.db["roles"].create_index("is_default")
        await self.db["sessions"].create_index([("user_id", 1), ("revoked_at", 1)])
        await self.db["sessions"].create_index("family_id")
        await self.db["sessions"].create_index("expires_at", expireAfterSeconds=0)
        await self.db["password_resets"].create_index([("user_id", 1), ("status", 1)])
        await self.db["password_resets"].create_index("created_at")
        await self.db["audit_logs"].create_index([("created_at", -1)])
        await self.db["audit_logs"].create_index([("actor_user_id", 1), ("created_at", -1)])
        await self.db["audit_logs"].create_index([("event_type", 1), ("created_at", -1)])
        await self.db["rate_limits"].create_index("expires_at", expireAfterSeconds=0)
        await self.db["chunks"].create_index("point_id", unique=True)
        await self.db["chunks"].create_index([("document_id", 1), ("active", 1)])
        await self.db["queries"].create_index([("user_id", 1), ("created_at", -1)])
        await self.db["tickets"].create_index([("status", 1), ("created_at", -1)])
        await self.db["tickets"].create_index("query_id", unique=True)

    async def ping_mongo(self) -> tuple[bool, Optional[str]]:
        """Check MongoDB Atlas connectivity via ping command."""
        if self.mongo_client is None:
            return False, "MONGODB_URI is not configured"
        try:
            await self.mongo_client.admin.command("ping")
            return True, None
        except Exception as exc:
            return False, str(exc)

    async def ping_qdrant(self, collection_name: str) -> tuple[bool, bool, Optional[str]]:
        """Check Qdrant connectivity and whether the target collection exists."""
        if self.qdrant_client is None:
            return False, False, "QDRANT_URL is not configured"
        try:
            collections_response = await self.qdrant_client.get_collections()
            names = {c.name for c in collections_response.collections}
            return True, collection_name in names, None
        except Exception as exc:
            return False, False, str(exc)


db_manager = DatabaseManager()


def get_database() -> AsyncDatabase:
    """FastAPI dependency returning the connected MongoDB database."""
    if db_manager.db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not connected",
        )
    return db_manager.db


def get_gridfs_bucket() -> AsyncGridFSBucket:
    """FastAPI dependency returning the connected GridFS bucket."""
    if db_manager.gridfs_bucket is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="File storage is not connected",
        )
    return db_manager.gridfs_bucket


def get_qdrant_client() -> AsyncQdrantClient:
    """FastAPI dependency returning the connected Qdrant client."""
    if db_manager.qdrant_client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Vector search store is not connected",
        )
    return db_manager.qdrant_client
