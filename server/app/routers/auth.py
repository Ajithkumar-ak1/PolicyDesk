import hmac
from datetime import datetime, timedelta, timezone
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.config import Settings, get_settings
from app.core.audit import log_audit_event
from app.core.rate_limit import check_rate_limit, get_client_ip
from app.core.rbac import get_default_role, resolve_user_response
from app.core.security import (
    clear_auth_cookies,
    create_access_token,
    create_session,
    generate_csrf_token,
    get_current_user,
    hash_password,
    hash_token,
    password_needs_rehash,
    revoke_all_user_sessions,
    revoke_session,
    rotate_refresh_session,
    set_auth_cookies,
    verify_password,
)
from app.db import get_database
from app.schemas.auth import (
    AuthSessionResponse,
    ChangePasswordRequest,
    LoginRequest,
    PasswordResetConfirm,
    PasswordResetRequestCreate,
    RegisterRequest,
    SessionItem,
    UserResponse,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _user_agent(request: Request) -> str:
    return request.headers.get("user-agent", "")


def _is_password_reused(
    new_password: str, current_hash: str, history: list[str], settings: Settings
) -> bool:
    candidates = [current_hash, *[h for h in history if h != current_hash]]
    return any(verify_password(new_password, h, settings=settings) for h in candidates)


@router.post(
    "/register",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Register a new user account with the DB-configured default role."""
    client_ip = get_client_ip(request, settings)
    await check_rate_limit(
        key=f"register:{client_ip}",
        max_requests=settings.register_rate_limit,
        window_seconds=settings.rate_limit_window_seconds,
        db=db,
        settings=settings,
    )

    email = _normalize_email(str(payload.email))
    users = db["users"]
    existing = await users.find_one({"email": email})
    if existing is not None:
        await log_audit_event(
            db,
            event_type="auth_register_duplicate",
            ip_address=client_ip,
            user_agent=_user_agent(request),
            success=False,
            details={"email": email},
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    default_role = await get_default_role(db)
    now = datetime.now(timezone.utc)
    pw_hash = hash_password(payload.password, settings=settings)
    doc = {
        "email": email,
        "password_hash": pw_hash,
        "password_history": [pw_hash],
        "role_id": str(default_role["_id"]),
        "status": "active",
        "token_version": 0,
        "failed_login_attempts": 0,
        "locked_until": None,
        "created_at": now,
        "updated_at": now,
        "last_login_at": now,
    }
    try:
        result = await users.insert_one(doc)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from exc

    user_id = str(result.inserted_id)
    doc["_id"] = result.inserted_id

    session_id, raw_refresh = await create_session(
        db,
        user_id=user_id,
        ip_address=client_ip,
        user_agent=_user_agent(request),
        settings=settings,
    )
    access_token = create_access_token(
        user_id,
        session_id=session_id,
        token_version=0,
        settings=settings,
    )
    csrf_token = generate_csrf_token()
    set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=raw_refresh,
        csrf_token=csrf_token,
        settings=settings,
    )

    await log_audit_event(
        db,
        event_type="auth_register_success",
        actor_user_id=user_id,
        target_user_id=user_id,
        ip_address=client_ip,
        user_agent=_user_agent(request),
        success=True,
        details={"role_id": str(default_role["_id"])},
    )
    user_resp = await resolve_user_response(db, doc)
    return AuthSessionResponse(user=user_resp)


@router.post("/login", response_model=AuthSessionResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Authenticate an existing user and issue HttpOnly session cookies."""
    client_ip = get_client_ip(request, settings)
    await check_rate_limit(
        key=f"login:{client_ip}",
        max_requests=settings.login_rate_limit,
        window_seconds=settings.rate_limit_window_seconds,
        db=db,
        settings=settings,
    )

    email = _normalize_email(str(payload.email))
    user_doc = await db["users"].find_one({"email": email})
    now = datetime.now(timezone.utc)

    if user_doc is None:
        await log_audit_event(
            db,
            event_type="auth_login_failed",
            ip_address=client_ip,
            user_agent=_user_agent(request),
            success=False,
            details={"reason": "invalid_credentials"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    locked_until = user_doc.get("locked_until")
    if locked_until is not None:
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if locked_until > now:
            await log_audit_event(
                db,
                event_type="auth_login_locked",
                actor_user_id=str(user_doc["_id"]),
                ip_address=client_ip,
                user_agent=_user_agent(request),
                success=False,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please try again later.",
            )

    if not verify_password(payload.password, user_doc["password_hash"], settings=settings):
        attempts = int(user_doc.get("failed_login_attempts", 0)) + 1
        update_fields: dict = {"failed_login_attempts": attempts, "updated_at": now}
        if attempts >= settings.max_failed_login_attempts:
            update_fields["locked_until"] = now + timedelta(
                seconds=settings.lockout_duration_seconds
            )
        await db["users"].update_one({"_id": user_doc["_id"]}, {"$set": update_fields})
        await log_audit_event(
            db,
            event_type="auth_login_failed",
            actor_user_id=str(user_doc["_id"]),
            ip_address=client_ip,
            user_agent=_user_agent(request),
            success=False,
            details={"failed_attempts": attempts},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if user_doc.get("status", "active") != "active":
        await log_audit_event(
            db,
            event_type="auth_login_suspended",
            actor_user_id=str(user_doc["_id"]),
            ip_address=client_ip,
            user_agent=_user_agent(request),
            success=False,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is suspended. Contact an administrator.",
        )

    login_updates: dict = {
        "failed_login_attempts": 0,
        "locked_until": None,
        "last_login_at": now,
        "updated_at": now,
    }
    if password_needs_rehash(user_doc["password_hash"], settings=settings):
        login_updates["password_hash"] = hash_password(payload.password, settings=settings)

    await db["users"].update_one({"_id": user_doc["_id"]}, {"$set": login_updates})

    user_id = str(user_doc["_id"])
    token_version = int(user_doc.get("token_version", 0))
    session_id, raw_refresh = await create_session(
        db,
        user_id=user_id,
        ip_address=client_ip,
        user_agent=_user_agent(request),
        settings=settings,
    )
    access_token = create_access_token(
        user_id,
        session_id=session_id,
        token_version=token_version,
        settings=settings,
    )
    csrf_token = generate_csrf_token()
    set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=raw_refresh,
        csrf_token=csrf_token,
        settings=settings,
    )

    await log_audit_event(
        db,
        event_type="auth_login_success",
        actor_user_id=user_id,
        ip_address=client_ip,
        user_agent=_user_agent(request),
        success=True,
    )
    user_resp = await resolve_user_response(db, user_doc)
    return AuthSessionResponse(user=user_resp)


@router.post("/refresh", response_model=AuthSessionResponse)
async def refresh_session(
    request: Request,
    response: Response,
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Rotate refresh token cookie and issue a new short-lived access token cookie."""
    client_ip = get_client_ip(request, settings)
    await check_rate_limit(
        key=f"refresh:{client_ip}",
        max_requests=settings.login_rate_limit * 2,
        window_seconds=settings.rate_limit_window_seconds,
        db=db,
        settings=settings,
    )

    raw_refresh = request.cookies.get(settings.refresh_cookie_name, "")
    try:
        user_doc, new_session_id, new_raw_refresh = await rotate_refresh_session(
            db,
            raw_refresh_token=raw_refresh,
            ip_address=client_ip,
            user_agent=_user_agent(request),
            settings=settings,
        )
    except HTTPException:
        clear_auth_cookies(response, settings=settings)
        raise

    user_id = str(user_doc["_id"])
    access_token = create_access_token(
        user_id,
        session_id=new_session_id,
        token_version=int(user_doc.get("token_version", 0)),
        settings=settings,
    )
    csrf_token = generate_csrf_token()
    set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=new_raw_refresh,
        csrf_token=csrf_token,
        settings=settings,
    )
    user_resp = await resolve_user_response(db, user_doc)
    return AuthSessionResponse(user=user_resp)


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    """Revoke the current server-side session and clear all auth cookies."""
    client_ip = get_client_ip(request, settings)
    raw_refresh = request.cookies.get(settings.refresh_cookie_name, "")
    session_id: Optional[str] = None
    if raw_refresh and "." in raw_refresh:
        candidate_sid = raw_refresh.split(".", 1)[0]
        session_doc = await db["sessions"].find_one({"_id": candidate_sid})
        if session_doc is not None and hmac.compare_digest(
            session_doc["refresh_token_hash"], hash_token(raw_refresh)
        ):
            session_id = candidate_sid
            await revoke_session(db, session_id, reason="logout")

    clear_auth_cookies(response, settings=settings)
    await log_audit_event(
        db,
        event_type="auth_logout",
        ip_address=client_ip,
        user_agent=_user_agent(request),
        success=True,
        details={"session_id": session_id},
    )
    return {"ok": True}


@router.post("/logout-all")
async def logout_all(
    request: Request,
    response: Response,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    """Revoke all active sessions for the current user and invalidate all access tokens."""
    uid_query = ObjectId(current_user.id) if ObjectId.is_valid(current_user.id) else current_user.id
    await db["users"].update_one({"_id": uid_query}, {"$inc": {"token_version": 1}})
    await revoke_all_user_sessions(db, current_user.id, reason="logout_all")
    clear_auth_cookies(response, settings=settings)
    await log_audit_event(
        db,
        event_type="auth_logout_all",
        actor_user_id=current_user.id,
        ip_address=get_client_ip(request, settings),
        user_agent=_user_agent(request),
        success=True,
    )
    return {"ok": True}


@router.get("/me", response_model=UserResponse)
async def me(current_user: UserResponse = Depends(get_current_user)) -> UserResponse:
    """Return the currently authenticated user's profile and live permissions."""
    return current_user


@router.get("/sessions", response_model=list[SessionItem])
async def list_my_sessions(
    request: Request,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
) -> list[SessionItem]:
    """List active sessions belonging to the authenticated user."""
    now = datetime.now(timezone.utc)
    docs = (
        await db["sessions"]
        .find({"user_id": current_user.id, "revoked_at": None})
        .sort("last_used_at", -1)
        .to_list(length=50)
    )
    current_sid = getattr(request.state, "auth_session_id", None)
    items: list[SessionItem] = []
    for doc in docs:
        exp = doc["expires_at"]
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= now:
            continue
        items.append(
            SessionItem(
                id=str(doc["_id"]),
                ip_address=doc.get("ip_address", "unknown"),
                user_agent=doc.get("user_agent", ""),
                created_at=doc["created_at"],
                last_used_at=doc.get("last_used_at", doc["created_at"]),
                expires_at=doc["expires_at"],
                is_current=str(doc["_id"]) == current_sid,
            )
        )
    return items


@router.delete("/sessions/{session_id}")
async def revoke_my_session(
    session_id: str,
    request: Request,
    response: Response,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    """Revoke a specific session owned by the authenticated user."""
    session_doc = await db["sessions"].find_one({"_id": session_id})
    if session_doc is None or session_doc.get("user_id") != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    await revoke_session(db, session_id, reason="user_revoked")
    if session_id == getattr(request.state, "auth_session_id", None):
        clear_auth_cookies(response, settings=settings)

    await log_audit_event(
        db,
        event_type="auth_session_revoked",
        actor_user_id=current_user.id,
        ip_address=get_client_ip(request, settings),
        user_agent=_user_agent(request),
        success=True,
        details={"session_id": session_id},
    )
    return {"ok": True}


@router.post("/change-password")
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    """Change password after verifying current password and enforcing password history."""
    client_ip = get_client_ip(request, settings)
    await check_rate_limit(
        key=f"change_pw:{client_ip}",
        max_requests=settings.password_rate_limit,
        window_seconds=settings.rate_limit_window_seconds,
        db=db,
        settings=settings,
    )

    uid_query = ObjectId(current_user.id) if ObjectId.is_valid(current_user.id) else current_user.id
    user_doc = await db["users"].find_one({"_id": uid_query})
    if user_doc is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    if not verify_password(payload.current_password, user_doc["password_hash"], settings=settings):
        await log_audit_event(
            db,
            event_type="auth_password_change_failed",
            actor_user_id=current_user.id,
            ip_address=client_ip,
            user_agent=_user_agent(request),
            success=False,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )

    history = list(user_doc.get("password_history", []))
    if _is_password_reused(payload.new_password, user_doc["password_hash"], history, settings):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password cannot reuse a recent password",
        )

    now = datetime.now(timezone.utc)
    new_hash = hash_password(payload.new_password, settings=settings)
    new_history = [new_hash, *history][: settings.password_history_count]
    new_token_version = int(user_doc.get("token_version", 0)) + 1

    await db["users"].update_one(
        {"_id": user_doc["_id"]},
        {
            "$set": {
                "password_hash": new_hash,
                "password_history": new_history,
                "token_version": new_token_version,
                "updated_at": now,
            }
        },
    )

    # Invalidate all existing sessions and issue a fresh session for the current client.
    await revoke_all_user_sessions(db, current_user.id, reason="password_changed")
    session_id, raw_refresh = await create_session(
        db,
        user_id=current_user.id,
        ip_address=client_ip,
        user_agent=_user_agent(request),
        settings=settings,
    )
    access_token = create_access_token(
        current_user.id,
        session_id=session_id,
        token_version=new_token_version,
        settings=settings,
    )
    set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=raw_refresh,
        csrf_token=generate_csrf_token(),
        settings=settings,
    )

    await log_audit_event(
        db,
        event_type="auth_password_changed",
        actor_user_id=current_user.id,
        ip_address=client_ip,
        user_agent=_user_agent(request),
        success=True,
    )
    return {"ok": True}


@router.post("/password-reset/request")
async def request_password_reset(
    payload: PasswordResetRequestCreate,
    request: Request,
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> dict[str, str | bool]:
    """Submit an administrator-assisted password reset request (no email required)."""
    client_ip = get_client_ip(request, settings)
    await check_rate_limit(
        key=f"pw_reset_req:{client_ip}",
        max_requests=settings.password_rate_limit,
        window_seconds=settings.rate_limit_window_seconds,
        db=db,
        settings=settings,
    )

    email = _normalize_email(str(payload.email))
    user_doc = await db["users"].find_one({"email": email})
    if user_doc is not None and user_doc.get("status", "active") == "active":
        user_id = str(user_doc["_id"])
        now = datetime.now(timezone.utc)
        await db["password_resets"].update_many(
            {"user_id": user_id, "status": {"$in": ["pending", "approved"]}},
            {"$set": {"status": "expired"}},
        )
        await db["password_resets"].insert_one(
            {
                "user_id": user_id,
                "user_email": email,
                "status": "pending",
                "reset_token_hash": None,
                "requested_ip": client_ip,
                "approved_by": None,
                "created_at": now,
                "expires_at": None,
                "completed_at": None,
            }
        )
        await log_audit_event(
            db,
            event_type="auth_password_reset_requested",
            target_user_id=user_id,
            ip_address=client_ip,
            user_agent=_user_agent(request),
            success=True,
        )

    return {
        "ok": True,
        "message": (
            "If an eligible account exists, your reset request has been submitted "
            "for administrator approval."
        ),
    }


@router.post("/password-reset/confirm")
async def confirm_password_reset(
    payload: PasswordResetConfirm,
    request: Request,
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    """Complete an approved administrator-assisted password reset using the one-time token."""
    client_ip = get_client_ip(request, settings)
    await check_rate_limit(
        key=f"pw_reset_confirm:{client_ip}",
        max_requests=settings.password_rate_limit,
        window_seconds=settings.rate_limit_window_seconds,
        db=db,
        settings=settings,
    )

    email = _normalize_email(str(payload.email))
    user_doc = await db["users"].find_one({"email": email})
    if user_doc is None or user_doc.get("status", "active") != "active":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token",
        )

    user_id = str(user_doc["_id"])
    reset_doc = await db["password_resets"].find_one(
        {"user_id": user_id, "status": "approved"}
    )
    now = datetime.now(timezone.utc)
    if reset_doc is None or not reset_doc.get("reset_token_hash"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token",
        )

    expires_at = reset_doc.get("expires_at")
    if expires_at is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token",
        )
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        await db["password_resets"].update_one(
            {"_id": reset_doc["_id"]}, {"$set": {"status": "expired"}}
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token",
        )

    if not hmac.compare_digest(reset_doc["reset_token_hash"], hash_token(payload.reset_token.strip())):
        await log_audit_event(
            db,
            event_type="auth_password_reset_failed",
            target_user_id=user_id,
            ip_address=client_ip,
            user_agent=_user_agent(request),
            success=False,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token",
        )

    history = list(user_doc.get("password_history", []))
    if _is_password_reused(payload.new_password, user_doc["password_hash"], history, settings):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password cannot reuse a recent password",
        )

    new_hash = hash_password(payload.new_password, settings=settings)
    new_history = [new_hash, *history][: settings.password_history_count]
    new_token_version = int(user_doc.get("token_version", 0)) + 1

    await db["users"].update_one(
        {"_id": user_doc["_id"]},
        {
            "$set": {
                "password_hash": new_hash,
                "password_history": new_history,
                "token_version": new_token_version,
                "failed_login_attempts": 0,
                "locked_until": None,
                "updated_at": now,
            }
        },
    )
    await db["password_resets"].update_one(
        {"_id": reset_doc["_id"]},
        {"$set": {"status": "completed", "completed_at": now, "reset_token_hash": None}},
    )
    await revoke_all_user_sessions(db, user_id, reason="password_reset")

    await log_audit_event(
        db,
        event_type="auth_password_reset_completed",
        target_user_id=user_id,
        ip_address=client_ip,
        user_agent=_user_agent(request),
        success=True,
    )
    return {"ok": True}
