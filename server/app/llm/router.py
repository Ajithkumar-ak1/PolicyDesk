import logging
import time
from dataclasses import dataclass
from typing import Callable, Optional

from app.config import Settings
from app.llm.base import BaseLLMProvider, LLMProviderError, LLMResult
from app.llm.gemini import GeminiProvider
from app.llm.groq import GroqProvider

logger = logging.getLogger(__name__)


class AllProvidersFailedError(Exception):
    """Raised when all configured LLM providers fail or are circuit-broken."""


@dataclass
class _CircuitState:
    consecutive_failures: int = 0
    open_until: float = 0.0


class LLMRouter:
    """Routes LLM generation from primary (Gemini) to fallback (Groq) with circuit breaking."""

    def __init__(
        self,
        providers: list[BaseLLMProvider],
        settings: Settings,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._providers = providers
        self._settings = settings
        self._clock = clock
        self._circuits: dict[str, _CircuitState] = {
            p.name: _CircuitState() for p in providers
        }

    @classmethod
    def from_settings(cls, settings: Settings) -> "LLMRouter":
        return cls(
            providers=[GeminiProvider(settings), GroqProvider(settings)],
            settings=settings,
        )

    def _is_circuit_open(self, provider_name: str) -> bool:
        state = self._circuits.setdefault(provider_name, _CircuitState())
        return self._clock() < state.open_until

    def _record_success(self, provider_name: str) -> None:
        state = self._circuits.setdefault(provider_name, _CircuitState())
        state.consecutive_failures = 0
        state.open_until = 0.0

    def _record_failure(self, provider_name: str) -> None:
        state = self._circuits.setdefault(provider_name, _CircuitState())
        state.consecutive_failures += 1
        if state.consecutive_failures >= self._settings.llm_circuit_failures:
            state.open_until = self._clock() + self._settings.llm_circuit_cooldown_seconds
            logger.warning(
                "Circuit opened for provider=%s for %.0fs after %d consecutive failures",
                provider_name,
                self._settings.llm_circuit_cooldown_seconds,
                state.consecutive_failures,
            )

    async def _call_with_5xx_retry(
        self, provider: BaseLLMProvider, system: str, prompt: str
    ) -> LLMResult:
        """Call provider once, retrying at most once for brief 5xx errors (never on 429)."""
        try:
            return await provider.generate(system, prompt)
        except LLMProviderError as exc:
            if exc.retryable_5xx and not exc.is_rate_limit:
                logger.info("Retrying provider=%s once after %s", provider.name, exc.error_type)
                return await provider.generate(system, prompt)
            raise

    async def generate(self, system: str, prompt: str) -> tuple[LLMResult, bool]:
        """Generate an answer using primary then fallback provider.

        Returns (LLMResult, fallback_used).
        Raises AllProvidersFailedError if no provider succeeds.
        """
        last_error: Optional[Exception] = None

        for idx, provider in enumerate(self._providers):
            if self._is_circuit_open(provider.name):
                logger.info("Skipping provider=%s (circuit open)", provider.name)
                continue

            started = self._clock()
            try:
                result = await self._call_with_5xx_retry(provider, system, prompt)
                self._record_success(provider.name)
                logger.info(
                    "LLM success provider=%s latency_ms=%d in_tokens=%s out_tokens=%s found=%s",
                    result.provider,
                    result.latency_ms,
                    result.input_tokens,
                    result.output_tokens,
                    result.found,
                )
                return result, idx > 0
            except LLMProviderError as exc:
                latency_ms = int((self._clock() - started) * 1000)
                self._record_failure(provider.name)
                logger.warning(
                    "LLM failure provider=%s latency_ms=%d error_type=%s detail=%s",
                    provider.name,
                    latency_ms,
                    exc.error_type,
                    exc,
                )
                last_error = exc

        raise AllProvidersFailedError(
            f"All LLM providers failed (last error: {last_error})"
        )
