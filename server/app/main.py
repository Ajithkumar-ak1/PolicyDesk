import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

import httpx

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.core.middleware import SecurityMiddleware
from app.core.rbac import ensure_default_roles
from app.db import db_manager
from app.routers import admin, auth, chat, documents, queries
from app.schemas.health import DependencyStatus, HealthResponse, QdrantStatus
from app.scripts.init_qdrant import ensure_qdrant_collection

logger = logging.getLogger(__name__)


async def _keepalive_loop(base_url: str, interval_seconds: int = 840) -> None:
    """Ping /health periodically to prevent free-tier inactivity shutdown."""
    url = f"{base_url.rstrip('/')}/health"
    async with httpx.AsyncClient(timeout=10.0) as client:
        while True:
            await asyncio.sleep(interval_seconds)
            try:
                await client.get(url)
            except Exception as exc:
                logger.debug("Keepalive ping failed: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Manage startup and shutdown of database and vector store clients."""
    settings = get_settings()
    await db_manager.connect(settings)

    if db_manager.db is not None:
        try:
            await db_manager.ensure_indexes()
            await ensure_default_roles(db_manager.db)
        except Exception as exc:
            logger.warning("MongoDB startup initialization failed: %s", exc)

    if db_manager.qdrant_client is not None:
        try:
            await ensure_qdrant_collection(
                client=db_manager.qdrant_client,
                collection_name=settings.qdrant_collection,
                embed_dim=settings.embed_dim,
            )
        except Exception as exc:
            logger.warning("Qdrant startup collection check failed: %s", exc)

    keepalive_task: asyncio.Task[None] | None = None
    keepalive_url = os.getenv("KEEPALIVE_URL") or os.getenv("RENDER_EXTERNAL_URL")
    if keepalive_url:
        keepalive_task = asyncio.create_task(_keepalive_loop(keepalive_url))

    yield

    if keepalive_task is not None:
        keepalive_task.cancel()
        try:
            await keepalive_task
        except asyncio.CancelledError:
            pass
    await db_manager.close()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()

    application = FastAPI(
        title="PolicyDesk API",
        version="0.1.0",
        lifespan=lifespan,
    )

    application.add_middleware(SecurityMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Authorization",
            "Accept",
            settings.csrf_header_name,
        ],
    )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception: %s", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An internal server error occurred"},
        )

    application.include_router(auth.router)
    application.include_router(admin.router)
    application.include_router(documents.router)
    application.include_router(chat.router)
    application.include_router(queries.router)

    @application.get("/health", response_model=HealthResponse, tags=["health"])
    async def health_check() -> HealthResponse:
        """Check connectivity to MongoDB Atlas and Qdrant Cloud."""
        mongo_ok, mongo_err = await db_manager.ping_mongo()
        qdrant_ok, collection_ok, qdrant_err = await db_manager.ping_qdrant(
            settings.qdrant_collection
        )
        if settings.is_production:
            if mongo_err:
                logger.warning("Health check MongoDB error: %s", mongo_err)
                mongo_err = "MongoDB connection failed"
            if qdrant_err:
                logger.warning("Health check Qdrant error: %s", qdrant_err)
                qdrant_err = "Qdrant connection failed"
        overall = "ok" if (mongo_ok and qdrant_ok) else "degraded"
        return HealthResponse(
            status=overall,
            mongodb=DependencyStatus(connected=mongo_ok, error=mongo_err),
            qdrant=QdrantStatus(
                connected=qdrant_ok,
                collection_exists=collection_ok,
                error=qdrant_err,
            ),
        )

    return application


app = create_app()
