import asyncio
import time
from typing import Optional

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.config import Settings
from app.llm.base import (
    BaseLLMProvider,
    LLMAnswerPayload,
    LLMProviderError,
    LLMResult,
    parse_llm_json,
)


class GeminiProvider(BaseLLMProvider):
    """Primary LLM provider using Google Gemini via google-genai."""

    name = "gemini"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: Optional[genai.Client] = None

    def _get_client(self) -> genai.Client:
        if not self._settings.gemini_api_key:
            raise LLMProviderError(
                "GEMINI_API_KEY is not configured", error_type="unconfigured"
            )
        if self._client is None:
            self._client = genai.Client(api_key=self._settings.gemini_api_key)
        return self._client

    async def generate(self, system: str, prompt: str) -> LLMResult:
        client = self._get_client()
        started = time.perf_counter()

        try:
            response = await asyncio.wait_for(
                asyncio.to_thread(
                    client.models.generate_content,
                    model=self._settings.primary_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system,
                        response_mime_type="application/json",
                        response_schema=LLMAnswerPayload,
                    ),
                ),
                timeout=self._settings.llm_timeout_seconds,
            )
        except asyncio.TimeoutError as exc:
            raise LLMProviderError("Gemini request timed out", error_type="timeout") from exc
        except genai_errors.APIError as exc:
            code = getattr(exc, "code", None)
            if code == 429:
                raise LLMProviderError(
                    str(exc), error_type="rate_limit_429", is_rate_limit=True
                ) from exc
            if isinstance(code, int) and 500 <= code < 600:
                raise LLMProviderError(
                    str(exc), error_type=f"http_{code}", retryable_5xx=True
                ) from exc
            raise LLMProviderError(str(exc), error_type="api_error") from exc
        except Exception as exc:
            msg = str(exc).lower()
            if "429" in msg:
                raise LLMProviderError(
                    str(exc), error_type="rate_limit_429", is_rate_limit=True
                ) from exc
            if any(code in msg for code in ("500", "502", "503", "504")):
                raise LLMProviderError(
                    str(exc), error_type="http_5xx", retryable_5xx=True
                ) from exc
            raise LLMProviderError(str(exc), error_type="api_error") from exc

        latency_ms = int((time.perf_counter() - started) * 1000)
        payload = parse_llm_json(getattr(response, "text", None))
        usage = getattr(response, "usage_metadata", None)

        return LLMResult(
            found=payload.found,
            answer=payload.answer,
            citation_ids=payload.citation_ids,
            provider=self.name,
            latency_ms=latency_ms,
            input_tokens=getattr(usage, "prompt_token_count", None),
            output_tokens=getattr(usage, "candidates_token_count", None),
        )
