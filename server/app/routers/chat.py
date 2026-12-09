from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.asynchronous.database import AsyncDatabase
from qdrant_client import AsyncQdrantClient

from app.config import Settings, get_settings
from app.core.rate_limit import check_rate_limit
from app.core.security import require_permission
from app.db import get_database, get_qdrant_client
from app.llm.router import LLMRouter
from app.schemas.auth import UserResponse
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.chat import handle_chat_question
from app.services.embeddings import EmbeddingService
from app.services.retrieval import RetrievalService, SearchUnavailableError

router = APIRouter(prefix="/chat", tags=["chat"])


@lru_cache
def _cached_llm_router() -> LLMRouter:
    return LLMRouter.from_settings(get_settings())


def get_llm_router() -> LLMRouter:
    """Provide the shared LLMRouter instance (preserves circuit-breaker state)."""
    return _cached_llm_router()


def get_retrieval_service(
    qdrant: AsyncQdrantClient = Depends(get_qdrant_client),
    settings: Settings = Depends(get_settings),
) -> RetrievalService:
    """Provide a configured RetrievalService."""
    return RetrievalService(
        qdrant=qdrant,
        embedder=EmbeddingService(settings=settings),
        settings=settings,
    )


@router.post("", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    current_user: UserResponse = Depends(require_permission("chat:ask")),
    db: AsyncDatabase = Depends(get_database),
    retrieval_service: RetrievalService = Depends(get_retrieval_service),
    llm_router: LLMRouter = Depends(get_llm_router),
    settings: Settings = Depends(get_settings),
) -> ChatResponse:
    """Answer a policy question with verified page citations or create an admin ticket."""
    clean_question = payload.question.strip()
    if not clean_question:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Question cannot be empty",
        )
    if len(clean_question) > settings.max_question_chars:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Question exceeds {settings.max_question_chars} characters",
        )

    await check_rate_limit(
        key=f"chat:{current_user.id}",
        max_requests=settings.chat_rate_limit,
        window_seconds=settings.rate_limit_window_seconds,
        db=db,
        settings=settings,
    )

    try:
        return await handle_chat_question(
            user_id=current_user.id,
            question=clean_question,
            db=db,
            retrieval_service=retrieval_service,
            llm_router=llm_router,
            settings=settings,
        )
    except SearchUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
