import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from bson import ObjectId
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import ValidationError
from pymongo.asynchronous.database import AsyncDatabase

from app.config import Settings, get_settings
from app.core.audit import log_audit_event
from app.core.rbac import resolve_user_response
from app.db import get_database
from app.schemas.auth import TokenPayload, UserResponse

_bearer_scheme = HTTPBearer(auto_error=False)
_JWT_ALGORITHM = "HS256"


def _build_hasher(settings: Optional[Settings] = None) -> PasswordHasher:
    cfg = settings or get_settings()
    return PasswordHasher(
        time_cost=cfg.argon2_time_cost,
        memory_cost=cfg.argon2_memory_cost,
        parallelism=cfg.argon2_parallelism,
        type=Type.ID,
    )


def hash_password(password: str, settings: Optional[Settings] = None) -> str:
    """Hash a plaintext password using Argon2id."""
    return _build_hasher(settings).hash(password)


def verify_password(
    plain_password: str, password_hash: str, settings: Optional[Settings] = None
) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _build_hasher(settings).verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str, settings: Optional[Settings] = None) -> bool:
    """Return True if an Argon2id hash should be upgraded to current parameters."""
    try:
        return _build_hasher(settings).check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def hash_token(raw_token: str) -> str:
    """Compute a SHA-256 hex digest for refresh or reset tokens."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_csrf_token() -> str:
    """Generate a cryptographically random CSRF token."""
    return secrets.token_urlsafe(32)


def generate_refresh_token() -> tuple[str, str, str]:
    """Generate (session_id, raw_refresh_token, refresh_token_hash)."""
    session_id = secrets.token_urlsafe(18)
    secret_part = secrets.token_urlsafe(32)
    raw = f"{session_id}.{secret_part}"
    return session_id, raw, hash_token(raw)


def _require_jwt_secret(cfg: Settings) -> str:
    if not cfg.jwt_secret or len(cfg.jwt_secret.encode("utf-8")) < 32:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication service is misconfigured",
        )
    return cfg.jwt_secret


def create_access_token(
    user_id: str,
    *,
    session_id: Optional[str] = None,
    token_version: int = 0,
    settings: Optional[Settings] = None,
) -> str:
    """Create a short-lived signed HS256 JWT access token."""
    cfg = settings or get_settings()
    secret = _require_jwt_secret(cfg)

    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=cfg.access_token_expire_minutes)
    payload = {
        "sub": user_id,
        "jti": session_id or secrets.token_urlsafe(16),
        "token_version": token_version,
        "iss": cfg.jwt_issuer,
        "aud": cfg.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=_JWT_ALGORITHM)


def decode_access_token(token: str, settings: Optional[Settings] = None) -> TokenPayload:
    """Decode and strictly validate a signed HS256 JWT access token."""
    cfg = settings or get_settings()
    secret = _require_jwt_secret(cfg)

    try:
        raw = jwt.decode(
            token,
            secret,
            algorithms=[_JWT_ALGORITHM],
            issuer=cfg.jwt_issuer,
            audience=cfg.jwt_audience,
            options={
                "require": ["exp", "iat", "iss", "aud", "sub", "jti", "token_version"],
            },
        )
        return TokenPayload.model_validate(raw)
    except (jwt.PyJWTError, ValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    csrf_token: str,
    settings: Optional[Settings] = None,
) -> None:
    """Attach HttpOnly auth cookies and readable CSRF double-submit cookie."""
    cfg = settings or get_settings()
    cookie_kwargs = {
        "secure": cfg.resolved_cookie_secure,
        "samesite": cfg.cookie_samesite,
        "path": cfg.cookie_path,
    }
    if cfg.cookie_domain:
        cookie_kwargs["domain"] = cfg.cookie_domain

    response.set_cookie(
        key=cfg.access_cookie_name,
        value=access_token,
        httponly=True,
        max_age=cfg.access_token_expire_minutes * 60,
        **cookie_kwargs,
    )
    response.set_cookie(
        key=cfg.refresh_cookie_name,
        value=refresh_token,
        httponly=True,
        max_age=cfg.refresh_token_expire_days * 86400,
        **cookie_kwargs,
    )
    response.set_cookie(
        key=cfg.csrf_cookie_name,
        value=csrf_token,
        httponly=False,
        max_age=cfg.refresh_token_expire_days * 86400,
        **cookie_kwargs,
    )


def clear_auth_cookies(response: Response, settings: Optional[Settings] = None) -> None:
    """Clear auth and CSRF cookies using matching attributes."""
    cfg = settings or get_settings()
    cookie_kwargs = {
        "secure": cfg.resolved_cookie_secure,
        "samesite": cfg.cookie_samesite,
        "path": cfg.cookie_path,
    }
    if cfg.cookie_domain:
        cookie_kwargs["domain"] = cfg.cookie_domain

    response.delete_cookie(key=cfg.access_cookie_name, httponly=True, **cookie_kwargs)
    response.delete_cookie(key=cfg.refresh_cookie_name, httponly=True, **cookie_kwargs)
    response.delete_cookie(key=cfg.csrf_cookie_name, httponly=False, **cookie_kwargs)


async def create_session(
    db: AsyncDatabase,
    *,
    user_id: str,
    ip_address: str,
    user_agent: str,
    settings: Optional[Settings] = None,
    family_id: Optional[str] = None,
) -> tuple[str, str]:
    """Create a server-side session record and return (session_id, raw_refresh_token)."""
    cfg = settings or get_settings()
    session_id, raw_refresh, refresh_hash = generate_refresh_token()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=cfg.refresh_token_expire_days)

    await db["sessions"].insert_one(
        {
            "_id": session_id,
            "user_id": user_id,
            "family_id": family_id or secrets.token_urlsafe(16),
            "refresh_token_hash": refresh_hash,
            "ip_address": ip_address,
            "user_agent": user_agent[:256] if user_agent else "",
            "created_at": now,
            "last_used_at": now,
            "expires_at": expires_at,
            "revoked_at": None,
            "revoked_reason": None,
            "replaced_by": None,
        }
    )
    return session_id, raw_refresh


async def revoke_session(
    db: AsyncDatabase, session_id: str, *, reason: str = "revoked"
) -> None:
    """Revoke a single session by ID."""
    now = datetime.now(timezone.utc)
    await db["sessions"].update_one(
        {"_id": session_id, "revoked_at": None},
        {"$set": {"revoked_at": now, "revoked_reason": reason}},
    )


async def revoke_all_user_sessions(
    db: AsyncDatabase,
    user_id: str,
    *,
    reason: str = "revoked_all",
    except_session_id: Optional[str] = None,
) -> None:
    """Revoke all active sessions for a user (optionally keeping one session)."""
    now = datetime.now(timezone.utc)
    query: dict = {"user_id": user_id, "revoked_at": None}
    if except_session_id:
        query["_id"] = {"$ne": except_session_id}
    await db["sessions"].update_many(
        query,
        {"$set": {"revoked_at": now, "revoked_reason": reason}},
    )


async def rotate_refresh_session(
    db: AsyncDatabase,
    *,
    raw_refresh_token: str,
    ip_address: str,
    user_agent: str,
    settings: Optional[Settings] = None,
) -> tuple[dict, str, str]:
    """Validate and rotate a refresh token, detecting reuse and revoking compromised families."""
    if not raw_refresh_token or "." not in raw_refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )

    session_id = raw_refresh_token.split(".", 1)[0]
    session_doc = await db["sessions"].find_one({"_id": session_id})
    if session_doc is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )

    presented_hash = hash_token(raw_refresh_token)
    if not hmac.compare_digest(session_doc["refresh_token_hash"], presented_hash):
        await log_audit_event(
            db,
            event_type="refresh_token_invalid",
            actor_user_id=session_doc.get("user_id"),
            ip_address=ip_address,
            user_agent=user_agent,
            success=False,
            details={"session_id": session_id},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )

    now = datetime.now(timezone.utc)
    if session_doc.get("revoked_at") is not None:
        # Refresh token reuse detected -> revoke entire token family!
        family_id = session_doc.get("family_id")
        if family_id:
            await db["sessions"].update_many(
                {"family_id": family_id, "revoked_at": None},
                {"$set": {"revoked_at": now, "revoked_reason": "reuse_detected"}},
            )
        await log_audit_event(
            db,
            event_type="refresh_token_reuse_detected",
            actor_user_id=session_doc.get("user_id"),
            ip_address=ip_address,
            user_agent=user_agent,
            success=False,
            details={"session_id": session_id, "family_id": family_id},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session compromised; please sign in again",
        )

    expires_at = session_doc["expires_at"]
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        await revoke_session(db, session_id, reason="expired")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired; please sign in again",
        )

    user_id = session_doc["user_id"]
    uid_query = ObjectId(user_id) if ObjectId.is_valid(user_id) else user_id
    user_doc = await db["users"].find_one({"_id": uid_query})
    if user_doc is None or user_doc.get("status", "active") != "active":
        await revoke_all_user_sessions(db, user_id, reason="account_inactive")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive or unavailable",
        )

    new_session_id, new_raw_refresh = await create_session(
        db,
        user_id=user_id,
        ip_address=ip_address,
        user_agent=user_agent,
        settings=settings,
        family_id=session_doc.get("family_id"),
    )
    await db["sessions"].update_one(
        {"_id": session_id},
        {
            "$set": {
                "revoked_at": now,
                "revoked_reason": "rotated",
                "replaced_by": new_session_id,
                "last_used_at": now,
            }
        },
    )
    return user_doc, new_session_id, new_raw_refresh


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    """FastAPI dependency returning the authenticated user with live DB permissions."""
    token: Optional[str] = request.cookies.get(settings.access_cookie_name)
    if not token and credentials is not None and credentials.scheme.lower() == "bearer":
        token = credentials.credentials

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(token, settings=settings)

    uid_query = ObjectId(payload.sub) if ObjectId.is_valid(payload.sub) else payload.sub
    user_doc = await db["users"].find_one({"_id": uid_query})
    if user_doc is None or user_doc.get("status", "active") != "active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if int(user_doc.get("token_version", 0)) != payload.token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been invalidated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    session_doc = await db["sessions"].find_one({"_id": payload.jti})
    if session_doc is not None and session_doc.get("revoked_at") is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )

    request.state.auth_user_id = payload.sub
    request.state.auth_session_id = payload.jti
    return await resolve_user_response(db, user_doc)


def require_permission(permission: str) -> Callable[..., UserResponse]:
    """Centralized dynamic permission-checking dependency."""

    async def _dependency(
        current_user: UserResponse = Depends(get_current_user),
    ) -> UserResponse:
        if permission not in current_user.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return current_user

    return _dependency


def require_any_permission(*permissions: str) -> Callable[..., UserResponse]:
    """Centralized dependency allowing access if the user holds any listed permission."""

    async def _dependency(
        current_user: UserResponse = Depends(get_current_user),
    ) -> UserResponse:
        if not any(perm in current_user.permissions for perm in permissions):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return current_user

    return _dependency
