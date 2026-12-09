import asyncio
import logging
import random
from typing import Optional

from fastembed import SparseTextEmbedding
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from qdrant_client import models

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

_BM25_MODEL_NAME = "Qdrant/bm25"


def _is_retryable_error(exc: Exception) -> bool:
    """Return True for transient 429/5xx API errors."""
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        return code == 429 or (isinstance(code, int) and 500 <= code < 600)
    message = str(exc).lower()
    return "429" in message or "rate limit" in message or "503" in message or "timeout" in message


class EmbeddingService:
    """Generates Gemini dense embeddings (768-dim) and FastEmbed BM25 sparse vectors."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()
        self._genai_client: Optional[genai.Client] = None
        self._bm25_model: Optional[SparseTextEmbedding] = None

    def _get_genai_client(self) -> genai.Client:
        if not self._settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured")
        if self._genai_client is None:
            self._genai_client = genai.Client(api_key=self._settings.gemini_api_key)
        return self._genai_client

    def _get_bm25_model(self) -> SparseTextEmbedding:
        if self._bm25_model is None:
            self._bm25_model = SparseTextEmbedding(model_name=_BM25_MODEL_NAME)
        return self._bm25_model

    async def _embed_single_dense(self, text: str) -> list[float]:
        """Embed one string via Gemini with exponential backoff on 429/5xx."""
        client = self._get_genai_client()
        max_attempts = 4
        base_delay = 1.0

        for attempt in range(1, max_attempts + 1):
            try:
                result = await asyncio.to_thread(
                    client.models.embed_content,
                    model=self._settings.embed_model,
                    contents=text,
                    config=types.EmbedContentConfig(
                        output_dimensionality=self._settings.embed_dim,
                    ),
                )
                if not result.embeddings or not result.embeddings[0].values:
                    raise RuntimeError("Gemini returned empty embedding values")
                values = list(result.embeddings[0].values)
                if len(values) != self._settings.embed_dim:
                    raise RuntimeError(
                        f"Expected {self._settings.embed_dim} dims, got {len(values)}"
                    )
                return values
            except Exception as exc:
                if attempt == max_attempts or not _is_retryable_error(exc):
                    raise
                delay = base_delay * (2 ** (attempt - 1)) + random.uniform(0, 0.5)
                logger.warning(
                    "Embedding attempt %d/%d failed (%s); retrying in %.2fs",
                    attempt,
                    max_attempts,
                    exc,
                    delay,
                )
                await asyncio.sleep(delay)

        raise RuntimeError("Unreachable embedding retry exit")

    async def embed_document_chunk(self, title: str, chunk_text: str) -> list[float]:
        """Embed a single document chunk using the required 'title: ... | text: ...' format."""
        formatted = f"title: {title} | text: {chunk_text}"
        return await self._embed_single_dense(formatted)

    async def embed_query(self, question: str) -> list[float]:
        """Embed a user question using the required 'task: question answering | query: ...' format."""
        formatted = f"task: question answering | query: {question}"
        return await self._embed_single_dense(formatted)

    async def embed_bm25_document(self, text: str) -> models.SparseVector:
        """Compute BM25 sparse vector for a document chunk."""
        model = self._get_bm25_model()
        sparse = await asyncio.to_thread(lambda: list(model.embed([text]))[0])
        return models.SparseVector(
            indices=sparse.indices.tolist(),
            values=sparse.values.tolist(),
        )

    async def embed_bm25_query(self, question: str) -> models.SparseVector:
        """Compute BM25 sparse vector for a search query using query_embed."""
        model = self._get_bm25_model()
        sparse = await asyncio.to_thread(lambda: list(model.query_embed(question))[0])
        return models.SparseVector(
            indices=sparse.indices.tolist(),
            values=sparse.values.tolist(),
        )
