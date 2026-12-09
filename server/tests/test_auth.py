from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import jwt
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.core.rate_limit import rate_limiter
from app.core.security import create_access_token, hash_password, verify_password
from app.db import get_database
from app.main import create_app


class FakeInsertResult:
    def __init__(self, inserted_id: str) -> None:
        self.inserted_id = inserted_id


class FakeCursor:
    def __init__(self, docs: list[dict]) -> None:
        self._docs = list(docs)
        self._skip = 0
        self._limit: int | None = None

    def sort(self, field: str, direction: int) -> "FakeCursor":
        self._docs.sort(key=lambda d: d.get(field) or "", reverse=(direction < 0))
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
        self._counter = len(self.docs)

    @staticmethod
    def _matches(doc: dict, query: dict) -> bool:
        for k, v in query.items():
            if isinstance(v, dict):
                if "$in" in v and doc.get(k) not in v["$in"]:
                    return False
                if "$ne" in v and doc.get(k) == v["$ne"]:
                    return False
            elif doc.get(k) != v:
                return False
        return True

    def find(self, query: dict | None = None) -> FakeCursor:
        q = query or {}
        return FakeCursor([d for d in self.docs if self._matches(d, q)])

    async def count_documents(self, query: dict | None = None) -> int:
        q = query or {}
        return sum(1 for d in self.docs if self._matches(d, q))

    async def find_one(self, query: dict) -> dict | None:
        for doc in self.docs:
            if self._matches(doc, query):
                return doc
        return None

    async def insert_one(self, doc: dict) -> FakeInsertResult:
        self._counter += 1
        new_id = doc.get("_id") or f"id-{self._counter}"
        stored = {"_id": new_id, **doc}
        self.docs.append(stored)
        return FakeInsertResult(new_id)

    async def update_one(self, query: dict, update: dict) -> None:
        doc = await self.find_one(query)
        if doc is None:
            return
        for k, v in update.get("$set", {}).items():
            doc[k] = v
        for k, v in update.get("$inc", {}).items():
            doc[k] = int(doc.get(k, 0)) + int(v)

    async def update_many(self, query: dict, update: dict) -> None:
        for doc in self.docs:
            if self._matches(doc, query):
                for k, v in update.get("$set", {}).items():
                    doc[k] = v
                for k, v in update.get("$inc", {}).items():
                    doc[k] = int(doc.get(k, 0)) + int(v)

    async def delete_one(self, query: dict) -> None:
        self.docs = [d for d in self.docs if not self._matches(d, query)]


class FakeDatabase:
    def __init__(self) -> None:
        self._cols: dict[str, FakeCollection] = {
            "users": FakeCollection(),
            "roles": FakeCollection(),
            "sessions": FakeCollection(),
            "password_resets": FakeCollection(),
            "audit_logs": FakeCollection(),
            "rate_limits": FakeCollection(),
            "tickets": FakeCollection(),
            "queries": FakeCollection(),
        }

    def __getitem__(self, name: str) -> FakeCollection:
        return self._cols.setdefault(name, FakeCollection())


def _test_settings(**overrides) -> Settings:
    params = {
        "ENVIRONMENT": "test",
        "JWT_SECRET": "test-secret-key-for-unit-tests-at-least-32-bytes!",
        "LOGIN_RATE_LIMIT": 10,
        "REGISTER_RATE_LIMIT": 10,
        "PASSWORD_RATE_LIMIT": 10,
        "RATE_LIMIT_WINDOW_SECONDS": 60,
        "RATE_LIMIT_USE_DB": False,
        "MAX_FAILED_LOGIN_ATTEMPTS": 3,
        "LOCKOUT_DURATION_SECONDS": 300,
    }
    params.update(overrides)
    return Settings(**params)


def _build_client(
    fake_db: FakeDatabase | None = None, settings: Settings | None = None
) -> tuple[TestClient, FakeDatabase]:
    rate_limiter.reset()
    db = fake_db or FakeDatabase()
    cfg = settings or _test_settings()
    app = create_app()
    app.dependency_overrides[get_database] = lambda: db
    app.dependency_overrides[get_settings] = lambda: cfg
    return TestClient(app), db


def _csrf_headers(client: TestClient) -> dict[str, str]:
    csrf = client.cookies.get("pd_csrf_token", "")
    return {"X-CSRF-Token": csrf}


def test_argon2id_hash_and_verify() -> None:
    hashed = hash_password("StrongPass123!")
    assert hashed != "StrongPass123!"
    assert hashed.startswith("$argon2id$")
    assert verify_password("StrongPass123!", hashed) is True
    assert verify_password("WrongPass!", hashed) is False


def test_register_weak_password_and_duplicate_and_cookie_storage() -> None:
    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        client, db = _build_client()
        with client:
            weak = client.post(
                "/auth/register",
                json={"email": "weak@example.com", "password": "short"},
            )
            assert weak.status_code == 422

            res = client.post(
                "/auth/register",
                json={
                    "email": "Alice@Example.com",
                    "password": "StrongPassword123!",
                    "role": "admin",
                },
            )
            assert res.status_code == 201
            data = res.json()
            assert "access_token" not in data
            assert data["user"]["email"] == "alice@example.com"
            assert data["user"]["role_name"] == "user"
            assert "pd_access_token" in client.cookies
            assert "pd_refresh_token" in client.cookies
            assert "pd_csrf_token" in client.cookies
            assert res.headers.get("x-content-type-options") == "nosniff"
            assert res.headers.get("x-frame-options") == "DENY"
            assert "content-security-policy" in res.headers

            dup = client.post(
                "/auth/register",
                json={"email": "alice@example.com", "password": "StrongPassword123!"},
            )
            assert dup.status_code == 409
            assert len(db["sessions"].docs) == 1


def test_login_lockout_and_suspended_account() -> None:
    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        client, db = _build_client()
        with client:
            reg = client.post(
                "/auth/register",
                json={"email": "bob@example.com", "password": "StrongPassword123!"},
            )
            assert reg.status_code == 201
            client.post("/auth/logout", headers=_csrf_headers(client))

            # 3 failed attempts -> locked out
            for _ in range(3):
                bad = client.post(
                    "/auth/login",
                    json={"email": "bob@example.com", "password": "WrongPassword123!"},
                )
                assert bad.status_code == 401
                assert bad.json()["detail"] == "Invalid email or password"

            locked = client.post(
                "/auth/login",
                json={"email": "bob@example.com", "password": "StrongPassword123!"},
            )
            assert locked.status_code == 429

            # Clear lockout, suspend account -> 403
            db["users"].docs[0]["locked_until"] = None
            db["users"].docs[0]["status"] = "suspended"
            suspended = client.post(
                "/auth/login",
                json={"email": "bob@example.com", "password": "StrongPassword123!"},
            )
            assert suspended.status_code == 403


def test_ip_rate_limiting_and_trusted_proxy() -> None:
    cfg = _test_settings(LOGIN_RATE_LIMIT=2, TRUSTED_PROXIES="127.0.0.1,testclient")
    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        client, _ = _build_client(settings=cfg)
        with client:
            # Spoofing X-Forwarded-For from untrusted peer ("testclient" is not an IP)
            for _ in range(2):
                r = client.post(
                    "/auth/login",
                    json={"email": "x@example.com", "password": "bad"},
                    headers={"X-Forwarded-For": "1.2.3.4"},
                )
                assert r.status_code == 401
            blocked = client.post(
                "/auth/login",
                json={"email": "x@example.com", "password": "bad"},
                headers={"X-Forwarded-For": "5.6.7.8"},
            )
            assert blocked.status_code == 429


def test_refresh_rotation_reuse_detection_and_csrf() -> None:
    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        client, db = _build_client()
        with client:
            client.post(
                "/auth/register",
                json={"email": "rot@example.com", "password": "StrongPassword123!"},
            )
            old_refresh = client.cookies.get("pd_refresh_token")
            assert old_refresh

            # CSRF missing -> 403
            no_csrf = client.post("/auth/refresh")
            assert no_csrf.status_code == 403

            # Valid rotation -> succeeds and issues new refresh token
            ok = client.post("/auth/refresh", headers=_csrf_headers(client))
            assert ok.status_code == 200
            new_refresh = client.cookies.get("pd_refresh_token")
            assert new_refresh and new_refresh != old_refresh

            # Reuse of old_refresh -> revokes entire token family!
            client.cookies.delete("pd_refresh_token")
            client.cookies.set("pd_refresh_token", old_refresh)
            reused = client.post("/auth/refresh", headers=_csrf_headers(client))
            assert reused.status_code == 401
            assert all(s["revoked_at"] is not None for s in db["sessions"].docs)


def test_dynamic_rbac_and_live_permission_enforcement() -> None:
    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        client, db = _build_client()
        with client:
            client.post(
                "/auth/register",
                json={"email": "dyn@example.com", "password": "StrongPassword123!"},
            )
            assert client.get("/admin/tickets").status_code == 403

            # Dynamically grant tickets:read to user's role in DB -> takes effect immediately
            user_role_id = db["users"].docs[0]["role_id"]
            for role in db["roles"].docs:
                if str(role["_id"]) == user_role_id:
                    role["permissions"].append("tickets:read")

            assert client.get("/admin/tickets").status_code == 200


def test_jwt_validation_and_session_revocation_and_restart() -> None:
    cfg = _test_settings()
    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        db = FakeDatabase()
        client, _ = _build_client(fake_db=db, settings=cfg)
        with client:
            client.post(
                "/auth/register",
                json={"email": "sess@example.com", "password": "StrongPassword123!"},
            )
            sessions = client.get("/auth/sessions").json()
            assert len(sessions) == 1
            sid = sessions[0]["id"]

            # Expired or wrong-audience JWT rejected
            bad_jwt = jwt.encode(
                {
                    "sub": db["users"].docs[0]["_id"],
                    "jti": sid,
                    "token_version": 0,
                    "iss": cfg.jwt_issuer,
                    "aud": "wrong-audience",
                    "iat": int(datetime.now(timezone.utc).timestamp()),
                    "exp": int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp()),
                },
                cfg.jwt_secret,
                algorithm="HS256",
            )
            # Simulate app restart with same DB (fresh client without cookies)
            client2, _ = _build_client(fake_db=db, settings=cfg)
            with client2:
                assert (
                    client2.get("/auth/me", headers={"Authorization": f"Bearer {bad_jwt}"}).status_code
                    == 401
                )
                valid_jwt = create_access_token(
                    str(db["users"].docs[0]["_id"]),
                    session_id=sid,
                    token_version=0,
                    settings=cfg,
                )
                assert (
                    client2.get(
                        "/auth/me", headers={"Authorization": f"Bearer {valid_jwt}"}
                    ).status_code
                    == 200
                )

            # Logout revokes session
            client.post("/auth/logout", headers=_csrf_headers(client))
            assert client.get("/auth/me").status_code == 401


def test_password_change_reuse_and_admin_assisted_reset() -> None:
    with (
        patch("app.main.db_manager.connect", new=AsyncMock()),
        patch("app.main.db_manager.close", new=AsyncMock()),
    ):
        client, db = _build_client()
        with client:
            client.post(
                "/auth/register",
                json={"email": "pw@example.com", "password": "StrongPassword123!"},
            )
            # Reuse current password fails
            reuse = client.post(
                "/auth/change-password",
                json={
                    "current_password": "StrongPassword123!",
                    "new_password": "StrongPassword123!",
                },
                headers=_csrf_headers(client),
            )
            assert reuse.status_code == 400

            # Change to new password succeeds
            ok = client.post(
                "/auth/change-password",
                json={
                    "current_password": "StrongPassword123!",
                    "new_password": "NewStrongPassword456!",
                },
                headers=_csrf_headers(client),
            )
            assert ok.status_code == 200
            client.post("/auth/logout", headers=_csrf_headers(client))

            # Request password reset (no email service)
            req = client.post(
                "/auth/password-reset/request",
                json={"email": "pw@example.com"},
            )
            assert req.status_code == 200
            reset_id = db["password_resets"].docs[0]["_id"]

            # Promote a second user to admin role in DB and approve reset
            admin_role = next(r for r in db["roles"].docs if r["name"] == "admin")
            db["users"].docs.append(
                {
                    "_id": "admin-1",
                    "email": "admin@example.com",
                    "password_hash": hash_password("AdminStrong123!"),
                    "password_history": [],
                    "role_id": str(admin_role["_id"]),
                    "status": "active",
                    "token_version": 0,
                }
            )
            client.post(
                "/auth/login",
                json={"email": "admin@example.com", "password": "AdminStrong123!"},
            )
            approved = client.post(
                f"/admin/password-resets/{reset_id}/approve",
                headers=_csrf_headers(client),
            )
            assert approved.status_code == 200
            reset_token = approved.json()["reset_token"]
            client.post("/auth/logout", headers=_csrf_headers(client))

            # Confirm password reset
            confirmed = client.post(
                "/auth/password-reset/confirm",
                json={
                    "email": "pw@example.com",
                    "reset_token": reset_token,
                    "new_password": "ResetStrongPassword789!",
                },
            )
            assert confirmed.status_code == 200

            # Login with new password succeeds
            login_res = client.post(
                "/auth/login",
                json={"email": "pw@example.com", "password": "ResetStrongPassword789!"},
            )
            assert login_res.status_code == 200
