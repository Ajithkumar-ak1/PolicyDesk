import json
import re
from abc import ABC, abstractmethod
from typing import Optional

from pydantic import BaseModel, Field, ValidationError


class LLMAnswerPayload(BaseModel):
    """Strict JSON schema expected from LLM responses."""

    found: bool
    answer: str
    citation_ids: list[str] = Field(default_factory=list)


class LLMResult(BaseModel):
    """Standardized output returned by any LLM provider."""

    found: bool
    answer: str
    citation_ids: list[str]
    provider: str
    latency_ms: int
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None


class LLMProviderError(Exception):
    """Normalized error raised by an LLM provider."""

    def __init__(
        self,
        message: str,
        *,
        error_type: str,
        retryable_5xx: bool = False,
        is_rate_limit: bool = False,
    ) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.retryable_5xx = retryable_5xx
        self.is_rate_limit = is_rate_limit


def parse_llm_json(raw_text: Optional[str]) -> LLMAnswerPayload:
    """Parse and validate the LLM's JSON response."""
    if not raw_text or not raw_text.strip():
        raise LLMProviderError("Empty output from LLM", error_type="empty_output")

    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LLMProviderError(
            f"Invalid JSON from LLM: {exc}", error_type="invalid_json"
        ) from exc

    try:
        return LLMAnswerPayload.model_validate(parsed)
    except ValidationError as exc:
        raise LLMProviderError(
            f"LLM JSON failed schema validation: {exc}", error_type="invalid_json"
        ) from exc


class BaseLLMProvider(ABC):
    """Common interface for all LLM providers."""

    name: str

    @abstractmethod
    async def generate(self, system: str, prompt: str) -> LLMResult:
        """Generate a structured policy answer."""
