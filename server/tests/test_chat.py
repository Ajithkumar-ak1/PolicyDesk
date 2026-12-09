from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.core.rate_limit import rate_limiter
from app.core.security import create_access_token
from app.db import get_database
from app.llm.base import BaseLLMProvider, LLMProviderError, LLMResult
from app.llm.router import LLMRouter
from app.main import create_app
from app.routers.chat import get_llm_router, get_retrieval_service
from app.schemas.retrieval import RetrievalResult, RetrievedChunk


class FakeInsertResult:
    def __init__(self, inserted_id: str) -> None:
        self.inserted_id = inserted_id


class FakeCollection:
    def __init__(self) -> None:
        self.docs: list[dict] = []
        self._counter = 0

    async def find_one(self, query: dict) -> dict | None:
        for d in self.docs:
            if all(d.get(k) == v for k, v in query.items()):
                return d
        return None

    async def insert_one(self, doc: dict) -> FakeInsertResult:
        self._counter += 1
        new_id = doc.get("_id") or f"id-{self._counter}"
        self.docs.append({"_id": new_id, **doc})
        return FakeInsertResult(new_id)


class FakeDatabase:
    def __init__(self) -> None:
        users = FakeCollection()
        users.docs.append(
            {"_id": "u1", "email": "user@example.com", "role": "user", "status": "active", "token_version": 0}
        )
        self.collections: dict[str, FakeCollection] = {
            "queries": FakeCollection(),
            "tickets": FakeCollection(),
            "users": users,
            "roles": FakeCollection(),
            "sessions": FakeCollection(),
            "audit_logs": FakeCollection(),
            "rate_limits": FakeCollection(),
        }

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections.setdefault(name, FakeCollection())


class StubProvider(BaseLLMProvider):
    def __init__(self, name: str, result: LLMResult | Exception) -> None:
        self.name = name
        self._result = result

    async def generate(self, system: str, prompt: str) -> LLMResult:
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


def _settings() -> Settings:
    return Settings(
        JWT_SECRET="test-secret-for-chat-tests-32bytes!",
        CHAT_RATE_LIMIT=3,
        RATE_LIMIT_WINDOW_SECONDS=60,
        MAX_QUESTION_CHARS=500,
    )


def _sample_retrieval(sufficient: bool = True) -> RetrievalResult:
    chunks = [
        RetrievedChunk(
            citation_id="C1",
            point_id="pt-1",
            document_id="doc-1",
            title="Leave Policy",
            page=3,
            chunk_index=0,
            text="Full-time employees receive 20 days of paid annual leave.",
            score=0.81,
        )
    ]
    return RetrievalResult(
        chunks=chunks,
        top_dense_score=0.81 if sufficient else 0.18,
        strong_keyword_match=sufficient,
        sufficient_evidence=sufficient,
        mode="hybrid",
    )


def _build_client(
    retrieval_result: RetrievalResult,
    router: LLMRouter,
) -> tuple[TestClient, FakeDatabase, str]:
    rate_limiter.reset()
    cfg = _settings()
    token = create_access_token("u1", settings=cfg)
    fake_db = FakeDatabase()

    retrieval_svc = MagicMock()
    retrieval_svc.retrieve = AsyncMock(return_value=retrieval_result)

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: cfg
    app.dependency_overrides[get_database] = lambda: fake_db
    app.dependency_overrides[get_retrieval_service] = lambda: retrieval_svc
    app.dependency_overrides[get_llm_router] = lambda: router

    return TestClient(app), fake_db, token


def test_chat_validates_citations_and_falls_back_when_gemini_disabled() -> None:
    router = LLMRouter(
        [
            StubProvider("gemini", LLMProviderError("disabled", error_type="api_error")),
            StubProvider(
                "groq",
                LLMResult(
                    found=True,
                    answer="Employees receive 20 days of paid annual leave.",
                    citation_ids=["C1", "C99"],  # C99 is hallucinated and must be stripped
                    provider="groq",
                    latency_ms=55,
                ),
            ),
        ],
        _settings(),
    )

    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        client, fake_db, token = _build_client(_sample_retrieval(True), router)
        with client:
            res = client.post(
                "/chat",
                headers={"Authorization": f"Bearer {token}"},
                json={"question": "How many annual leave days do employees get?"},
            )

    assert res.status_code == 200
    data = res.json()
    assert data["found"] is True
    assert data["provider"] == "groq"
    assert data["ticket_created"] is False
    assert len(data["citations"]) == 1
    assert data["citations"][0]["document_id"] == "doc-1"
    assert data["citations"][0]["title"] == "Leave Policy"
    assert data["citations"][0]["page"] == 3
    assert fake_db["queries"].docs[0]["fallback_used"] is True
    assert len(fake_db["tickets"].docs) == 0


def test_chat_low_confidence_skips_llm_and_creates_ticket() -> None:
    router = LLMRouter(
        [StubProvider("gemini", LLMProviderError("should not run", error_type="api_error"))],
        _settings(),
    )

    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        client, fake_db, token = _build_client(_sample_retrieval(False), router)
        with client:
            res = client.post(
                "/chat",
                headers={"Authorization": f"Bearer {token}"},
                json={"question": "What is the office Wi-Fi password?"},
            )

    assert res.status_code == 200
    data = res.json()
    assert data["found"] is False
    assert data["provider"] == "none"
    assert data["ticket_created"] is True
    assert len(fake_db["tickets"].docs) == 1
    assert fake_db["tickets"].docs[0]["status"] == "open"


def test_chat_both_llms_fail_returns_passages_with_unavailable() -> None:
    router = LLMRouter(
        [
            StubProvider("gemini", LLMProviderError("down", error_type="timeout")),
            StubProvider("groq", LLMProviderError("down", error_type="timeout")),
        ],
        _settings(),
    )

    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        client, fake_db, token = _build_client(_sample_retrieval(True), router)
        with client:
            res = client.post(
                "/chat",
                headers={"Authorization": f"Bearer {token}"},
                json={"question": "How many annual leave days do employees get?"},
            )

    assert res.status_code == 200
    data = res.json()
    assert data["found"] is False
    assert data["provider"] == "unavailable"
    assert "AI answer unavailable" in data["answer"]
    assert len(data["citations"]) == 1
    assert fake_db["queries"].docs[0]["status"] == "error"


def test_chat_rate_limit_enforced_per_user() -> None:
    router = LLMRouter(
        [
            StubProvider(
                "gemini",
                LLMResult(
                    found=True,
                    answer="20 days.",
                    citation_ids=["C1"],
                    provider="gemini",
                    latency_ms=20,
                ),
            )
        ],
        _settings(),
    )

    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        client, _, token = _build_client(_sample_retrieval(True), router)
        with client:
            for _ in range(3):
                r = client.post(
                    "/chat",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"question": "Leave days?"},
                )
                assert r.status_code == 200

            blocked = client.post(
                "/chat",
                headers={"Authorization": f"Bearer {token}"},
                json={"question": "Leave days?"},
            )
            assert blocked.status_code == 429
