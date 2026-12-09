import pytest

from app.config import Settings
from app.llm.base import BaseLLMProvider, LLMProviderError, LLMResult, parse_llm_json
from app.llm.router import AllProvidersFailedError, LLMRouter


class FakeProvider(BaseLLMProvider):
    def __init__(self, name: str, outcomes: list[LLMResult | Exception]) -> None:
        self.name = name
        self._outcomes = list(outcomes)
        self.calls = 0

    async def generate(self, system: str, prompt: str) -> LLMResult:
        self.calls += 1
        outcome = self._outcomes.pop(0) if self._outcomes else LLMProviderError(
            "exhausted", error_type="api_error"
        )
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _settings() -> Settings:
    return Settings(
        LLM_CIRCUIT_FAILURES=3,
        LLM_CIRCUIT_COOLDOWN_SECONDS=60.0,
    )


def _ok(provider: str, found: bool = True) -> LLMResult:
    return LLMResult(
        found=found,
        answer="20 days" if found else "",
        citation_ids=["C1"] if found else [],
        provider=provider,
        latency_ms=42,
        input_tokens=100,
        output_tokens=20,
    )


def test_parse_llm_json_variants() -> None:
    p1 = parse_llm_json('{"found": true, "answer": "Yes", "citation_ids": ["C1"]}')
    assert p1.found is True
    assert p1.citation_ids == ["C1"]

    p2 = parse_llm_json('```json\n{"found": false, "answer": "", "citation_ids": []}\n```')
    assert p2.found is False

    with pytest.raises(LLMProviderError) as empty_err:
        parse_llm_json("   ")
    assert empty_err.value.error_type == "empty_output"

    with pytest.raises(LLMProviderError) as bad_json:
        parse_llm_json("{not valid json")
    assert bad_json.value.error_type == "invalid_json"


@pytest.mark.asyncio
async def test_router_falls_back_to_groq_without_retrying_429() -> None:
    gemini = FakeProvider(
        "gemini",
        [LLMProviderError("rate limited", error_type="rate_limit_429", is_rate_limit=True)],
    )
    groq = FakeProvider("groq", [_ok("groq")])
    router = LLMRouter([gemini, groq], _settings())

    result, fallback_used = await router.generate("sys", "prompt")

    assert result.provider == "groq"
    assert fallback_used is True
    assert gemini.calls == 1  # No retry on 429
    assert groq.calls == 1


@pytest.mark.asyncio
async def test_router_retries_5xx_once_before_fallback() -> None:
    gemini = FakeProvider(
        "gemini",
        [
            LLMProviderError("503", error_type="http_503", retryable_5xx=True),
            _ok("gemini"),
        ],
    )
    groq = FakeProvider("groq", [_ok("groq")])
    router = LLMRouter([gemini, groq], _settings())

    result, fallback_used = await router.generate("sys", "prompt")

    assert result.provider == "gemini"
    assert fallback_used is False
    assert gemini.calls == 2
    assert groq.calls == 0


@pytest.mark.asyncio
async def test_router_circuit_breaker_skips_after_3_failures_and_recovers() -> None:
    now = [100.0]
    gemini = FakeProvider(
        "gemini",
        [
            LLMProviderError("t1", error_type="timeout"),
            LLMProviderError("t2", error_type="timeout"),
            LLMProviderError("t3", error_type="timeout"),
            _ok("gemini"),
        ],
    )
    groq = FakeProvider("groq", [_ok("groq"), _ok("groq"), _ok("groq"), _ok("groq")])
    router = LLMRouter([gemini, groq], _settings(), clock=lambda: now[0])

    # 3 consecutive failures open Gemini's circuit
    for _ in range(3):
        res, fb = await router.generate("sys", "prompt")
        assert res.provider == "groq"
        assert fb is True
    assert gemini.calls == 3

    # 4th call within 60s skips Gemini completely
    now[0] = 120.0
    res4, fb4 = await router.generate("sys", "prompt")
    assert res4.provider == "groq"
    assert gemini.calls == 3

    # After 60s cooldown, Gemini is tried again and succeeds
    now[0] = 165.0
    res5, fb5 = await router.generate("sys", "prompt")
    assert res5.provider == "gemini"
    assert fb5 is False
    assert gemini.calls == 4


@pytest.mark.asyncio
async def test_found_false_is_not_a_failure() -> None:
    gemini = FakeProvider(
        "gemini",
        [_ok("gemini", found=False), _ok("gemini", found=False), _ok("gemini", found=False), _ok("gemini", found=True)],
    )
    groq = FakeProvider("groq", [])
    router = LLMRouter([gemini, groq], _settings())

    for _ in range(4):
        res, fb = await router.generate("sys", "prompt")
        assert res.provider == "gemini"
        assert fb is False
    assert gemini.calls == 4


@pytest.mark.asyncio
async def test_both_providers_fail_raises() -> None:
    gemini = FakeProvider("gemini", [LLMProviderError("down", error_type="timeout")])
    groq = FakeProvider("groq", [LLMProviderError("down", error_type="timeout")])
    router = LLMRouter([gemini, groq], _settings())

    with pytest.raises(AllProvidersFailedError):
        await router.generate("sys", "prompt")
