import asyncio
import time
from typing import Optional

import groq
from groq import AsyncGroq

from app.config import Settings
from app.llm.base import BaseLLMProvider, LLMProviderError, LLMResult, parse_llm_json


class GroqProvider(BaseLLMProvider):
    """Fallback LLM provider using Groq."""

    name = "groq"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: Optional[AsyncGroq] = None

    def _get_client(self) -> AsyncGroq:
        if not self._settings.groq_api_key:
            raise LLMProviderError(
                "GROQ_API_KEY is not configured", error_type="unconfigured"
            )
        if self._client is None:
            self._client = AsyncGroq(
                api_key=self._settings.groq_api_key,
                timeout=self._settings.llm_timeout_seconds,
            )
        return self._client

    async def generate(self, system: str, prompt: str) -> LLMResult:
        client = self._get_client()
        started = time.perf_counter()

        try:
            response = await asyncio.wait_for(
                client.chat.completions.create(
                    model=self._settings.fallback_model,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": prompt},
                    ],
                    response_format={"type": "json_object"},
                ),
                timeout=self._settings.llm_timeout_seconds,
            )
        except (asyncio.TimeoutError, groq.APITimeoutError) as exc:
            raise LLMProviderError("Groq request timed out", error_type="timeout") from exc
        except groq.RateLimitError as exc:
            raise LLMProviderError(
                str(exc), error_type="rate_limit_429", is_rate_limit=True
            ) from exc
        except groq.APIStatusError as exc:
            status_code = getattr(exc, "status_code", 0)
            if 500 <= status_code < 600:
                raise LLMProviderError(
                    str(exc), error_type=f"http_{status_code}", retryable_5xx=True
                ) from exc
            raise LLMProviderError(str(exc), error_type="api_error") from exc
        except Exception as exc:
            raise LLMProviderError(str(exc), error_type="api_error") from exc

        latency_ms = int((time.perf_counter() - started) * 1000)
        raw_content = response.choices[0].message.content if response.choices else None
        payload = parse_llm_json(raw_content)
        usage = getattr(response, "usage", None)

        return LLMResult(
            found=payload.found,
            answer=payload.answer,
            citation_ids=payload.citation_ids,
            provider=self.name,
            latency_ms=latency_ms,
            input_tokens=getattr(usage, "prompt_tokens", None),
            output_tokens=getattr(usage, "completion_tokens", None),
        )
