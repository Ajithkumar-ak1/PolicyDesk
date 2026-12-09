from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.core.security import create_access_token
from app.db import get_database
from app.main import create_app


class FakeCursor:
    def __init__(self, docs: list[dict]) -> None:
        self._docs = docs
        self._skip = 0
        self._limit: int | None = None

    def sort(self, field: str, direction: int) -> "FakeCursor":
        self._docs.sort(key=lambda d: d.get(field, ""), reverse=(direction < 0))
        return self

    def skip(self, count: int) -> "FakeCursor":
        self._skip = count
        return self

    def limit(self, count: int) -> "FakeCursor":
        self._limit = count
        return self

    async def to_list(self, length: int | None = None) -> list[dict]:
        sliced = self._docs[self._skip :]
        cap = self._limit if self._limit is not None else length
        return list(sliced[:cap] if cap is not None else sliced)


class FakeCollection:
    def __init__(self, seed: list[dict] | None = None) -> None:
        self.docs: list[dict] = list(seed or [])

    def find(
        self, query: dict | None = None, projection: dict | None = None
    ) -> FakeCursor:
        q = query or {}
        matched = [
            d
            for d in self.docs
            if all(
                (d.get(k) in v["$in"] if isinstance(v, dict) and "$in" in v else d.get(k) == v)
                for k, v in q.items()
            )
        ]
        return FakeCursor(matched)

    async def count_documents(self, query: dict | None = None) -> int:
        q = query or {}
        return sum(1 for d in self.docs if all(d.get(k) == v for k, v in q.items()))

    async def find_one(self, query: dict) -> dict | None:
        for d in self.docs:
            if all(d.get(k) == v for k, v in query.items()):
                return d
        return None

    async def insert_one(self, doc: dict) -> None:
        new_id = doc.get("_id") or f"id-{len(self.docs) + 1}"
        self.docs.append({"_id": new_id, **doc})

    async def update_one(self, query: dict, update: dict) -> None:
        doc = await self.find_one(query)
        if doc is not None:
            doc.update(update.get("$set", {}))


class FakeDatabase:
    def __init__(self, queries: list[dict], tickets: list[dict]) -> None:
        users = FakeCollection(
            [
                {"_id": "u1", "email": "u1@example.com", "role": "user", "status": "active", "token_version": 0},
                {"_id": "u2", "email": "u2@example.com", "role": "user", "status": "active", "token_version": 0},
                {"_id": "a1", "email": "admin@example.com", "role": "admin", "status": "active", "token_version": 0},
            ]
        )
        self._cols: dict[str, FakeCollection] = {
            "queries": FakeCollection(queries),
            "tickets": FakeCollection(tickets),
            "users": users,
            "roles": FakeCollection(),
            "sessions": FakeCollection(),
            "audit_logs": FakeCollection(),
            "rate_limits": FakeCollection(),
        }

    def __getitem__(self, name: str) -> FakeCollection:
        return self._cols.setdefault(name, FakeCollection())


def _settings() -> Settings:
    return Settings(JWT_SECRET="test-secret-phase7-32-bytes-long!!")


def test_feedback_ownership_tickets_and_dashboard_stats() -> None:
    now = datetime.now(timezone.utc)
    queries = [
        {
            "_id": "q1",
            "user_id": "u1",
            "question": "How many vacation days?",
            "answer": "20 days.",
            "citations": [],
            "status": "answered",
            "provider": "gemini",
            "fallback_used": False,
            "latency_ms": 120,
            "feedback": None,
            "created_at": now,
        },
        {
            "_id": "q2",
            "user_id": "u1",
            "question": "Is gym reimbursed?",
            "answer": "I don't know.",
            "citations": [],
            "status": "unanswered",
            "provider": "groq",
            "fallback_used": True,
            "latency_ms": 200,
            "feedback": None,
            "created_at": now,
        },
    ]
    tickets = [
        {
            "_id": "t1",
            "query_id": "q2",
            "user_id": "u1",
            "question": "Is gym reimbursed?",
            "status": "open",
            "admin_reply": None,
            "created_at": now,
            "resolved_at": None,
        }
    ]

    cfg = _settings()
    u1_token = create_access_token("u1", settings=cfg)
    u2_token = create_access_token("u2", settings=cfg)
    admin_token = create_access_token("a1", settings=cfg)

    fake_db = FakeDatabase(queries, tickets)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: cfg
    app.dependency_overrides[get_database] = lambda: fake_db

    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        with TestClient(app) as client:
            # 1. Owner can submit feedback; non-owner gets 403
            forbidden_fb = client.post(
                "/queries/q1/feedback",
                headers={"Authorization": f"Bearer {u2_token}"},
                json={"feedback": "up"},
            )
            assert forbidden_fb.status_code == 403

            ok_fb = client.post(
                "/queries/q1/feedback",
                headers={"Authorization": f"Bearer {u1_token}"},
                json={"feedback": "up"},
            )
            assert ok_fb.status_code == 200
            assert ok_fb.json() == {"query_id": "q1", "feedback": "up"}

            # 2. Regular user cannot access admin tickets or stats
            assert (
                client.get("/admin/tickets", headers={"Authorization": f"Bearer {u1_token}"}).status_code
                == 403
            )
            assert (
                client.get("/admin/stats", headers={"Authorization": f"Bearer {u1_token}"}).status_code
                == 403
            )

            # 3. Admin lists open tickets and resolves t1
            open_tickets = client.get(
                "/admin/tickets?status=open&page=1&page_size=6",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert open_tickets.status_code == 200
            assert open_tickets.json()["total"] == 1
            assert len(open_tickets.json()["items"]) == 1

            resolved = client.patch(
                "/admin/tickets/t1",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"admin_reply": "Yes, up to $50/month.", "status": "resolved"},
            )
            assert resolved.status_code == 200
            assert resolved.json()["status"] == "resolved"
            assert resolved.json()["admin_reply"] == "Yes, up to $50/month."

            # 4. User sees admin reply in /queries/mine
            mine = client.get(
                "/queries/mine?page=1&page_size=5",
                headers={"Authorization": f"Bearer {u1_token}"},
            )
            assert mine.status_code == 200
            mine_payload = mine.json()
            assert mine_payload["total"] == 2
            by_id = {item["id"]: item for item in mine_payload["items"]}
            assert by_id["q2"]["ticket_status"] == "resolved"
            assert by_id["q2"]["admin_reply"] == "Yes, up to $50/month."

            # 5. Admin dashboard stats
            stats = client.get(
                "/admin/stats",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            assert stats.status_code == 200
            s = stats.json()
            assert s["total_queries"] == 2
            assert s["answered_count"] == 1
            assert s["answered_pct"] == 50.0
            assert s["unanswered_count"] == 1
            assert s["open_tickets_count"] == 0
            assert s["feedback_up"] == 1
            assert s["feedback_down"] == 0
            assert s["avg_latency_ms"] == 160.0
            assert s["fallback_count"] == 1
            assert len(s["unanswered_list"]) == 1
