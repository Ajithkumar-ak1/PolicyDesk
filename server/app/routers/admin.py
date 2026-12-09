import math
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.config import Settings, get_settings
from app.core.audit import log_audit_event
from app.core.rate_limit import get_client_ip
from app.core.rbac import ensure_default_roles
from app.core.security import hash_token, require_permission, revoke_all_user_sessions
from app.db import get_database
from app.schemas.auth import (
    AdminUserItem,
    AdminUserUpdateRequest,
    AuditLogItem,
    PasswordResetApproveResponse,
    PasswordResetRequestItem,
    RoleCreateRequest,
    RoleResponse,
    RoleUpdateRequest,
    UserResponse,
)
from app.schemas.queries import (
    AdminStatsResponse,
    PaginatedTicketsResponse,
    ResolveTicketRequest,
    TicketResponse,
    TicketStatus,
    UnansweredItem,
)

router = APIRouter(prefix="/admin", tags=["admin"])


def _to_ticket_response(doc: dict) -> TicketResponse:
    return TicketResponse(
        id=str(doc["_id"]),
        query_id=doc["query_id"],
        user_id=doc["user_id"],
        question=doc["question"],
        status=doc["status"],
        admin_reply=doc.get("admin_reply"),
        created_at=doc["created_at"],
        resolved_at=doc.get("resolved_at"),
    )


def _to_role_response(doc: dict) -> RoleResponse:
    return RoleResponse(
        id=str(doc["_id"]),
        name=doc["name"],
        description=doc.get("description", ""),
        permissions=sorted({str(p) for p in doc.get("permissions", [])}),
        is_default=bool(doc.get("is_default", False)),
        is_system=bool(doc.get("is_system", False)),
    )


@router.get("/ping")
async def admin_ping(
    current_user: UserResponse = Depends(require_permission("admin:ping")),
) -> dict[str, str | bool]:
    """Verify administrative access."""
    return {"ok": True, "admin_email": str(current_user.email)}


@router.get("/tickets", response_model=PaginatedTicketsResponse)
async def list_tickets(
    ticket_status: Optional[TicketStatus] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=6, ge=1, le=50),
    _actor: UserResponse = Depends(require_permission("tickets:read")),
    db: AsyncDatabase = Depends(get_database),
) -> PaginatedTicketsResponse:
    """List escalated unanswered-question tickets with server-side pagination."""
    query: dict = {}
    if ticket_status is not None:
        query["status"] = ticket_status

    total = await db["tickets"].count_documents(query)
    total_pages = max(1, math.ceil(total / page_size))
    skip = (page - 1) * page_size

    docs = (
        await db["tickets"]
        .find(query)
        .sort("created_at", -1)
        .skip(skip)
        .limit(page_size)
        .to_list(length=page_size)
    )
    return PaginatedTicketsResponse(
        items=[_to_ticket_response(d) for d in docs],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.patch("/tickets/{ticket_id}", response_model=TicketResponse)
async def resolve_ticket(
    ticket_id: str,
    payload: ResolveTicketRequest,
    _actor: UserResponse = Depends(require_permission("tickets:write")),
    db: AsyncDatabase = Depends(get_database),
) -> TicketResponse:
    """Reply to and resolve (or reopen) an escalated ticket."""
    oid = ObjectId(ticket_id) if ObjectId.is_valid(ticket_id) else ticket_id
    existing = await db["tickets"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found",
        )

    resolved_at = datetime.now(timezone.utc) if payload.status == "resolved" else None
    update_fields = {
        "admin_reply": payload.admin_reply.strip(),
        "status": payload.status,
        "resolved_at": resolved_at,
    }
    await db["tickets"].update_one({"_id": oid}, {"$set": update_fields})
    updated = {**existing, **update_fields}
    return _to_ticket_response(updated)


@router.get("/stats", response_model=AdminStatsResponse)
async def get_admin_stats(
    unanswered_page: int = Query(default=1, ge=1),
    unanswered_page_size: int = Query(default=5, ge=1, le=50),
    _actor: UserResponse = Depends(require_permission("admin:stats")),
    db: AsyncDatabase = Depends(get_database),
) -> AdminStatsResponse:
    """Return dashboard metrics and paginated unanswered questions."""
    queries = (
        await db["queries"]
        .find(
            {},
            {
                "status": 1,
                "feedback": 1,
                "fallback_used": 1,
                "latency_ms": 1,
                "question": 1,
                "created_at": 1,
            },
        )
        .sort("created_at", -1)
        .to_list(length=None)
    )
    tickets = (
        await db["tickets"].find({}, {"query_id": 1, "status": 1}).to_list(length=None)
    )
    tickets_by_query = {t["query_id"]: t for t in tickets}

    total = len(queries)
    answered = sum(1 for q in queries if q.get("status") == "answered")
    unanswered_docs = [q for q in queries if q.get("status") == "unanswered"]
    feedback_up = sum(1 for q in queries if q.get("feedback") == "up")
    feedback_down = sum(1 for q in queries if q.get("feedback") == "down")
    fallback_count = sum(1 for q in queries if q.get("fallback_used") is True)
    open_tickets_count = sum(1 for t in tickets if t.get("status") == "open")

    latencies = [float(q["latency_ms"]) for q in queries if q.get("latency_ms") is not None]
    avg_latency = round(sum(latencies) / len(latencies), 1) if latencies else 0.0
    answered_pct = round((answered / total) * 100.0, 1) if total else 0.0

    unanswered_total = len(unanswered_docs)
    unanswered_total_pages = max(1, math.ceil(unanswered_total / unanswered_page_size))
    start = (unanswered_page - 1) * unanswered_page_size
    end = start + unanswered_page_size

    unanswered_list = [
        UnansweredItem(
            query_id=str(q["_id"]),
            question=q["question"],
            created_at=q["created_at"],
            ticket_status=(
                tickets_by_query[str(q["_id"])]["status"]
                if str(q["_id"]) in tickets_by_query
                else None
            ),
        )
        for q in unanswered_docs[start:end]
    ]

    return AdminStatsResponse(
        total_queries=total,
        answered_count=answered,
        answered_pct=answered_pct,
        unanswered_count=unanswered_total,
        open_tickets_count=open_tickets_count,
        feedback_up=feedback_up,
        feedback_down=feedback_down,
        avg_latency_ms=avg_latency,
        fallback_count=fallback_count,
        unanswered_list=unanswered_list,
        unanswered_total=unanswered_total,
        unanswered_page=unanswered_page,
        unanswered_page_size=unanswered_page_size,
        unanswered_total_pages=unanswered_total_pages,
    )


@router.get("/roles", response_model=list[RoleResponse])
async def list_roles(
    _actor: UserResponse = Depends(require_permission("roles:read")),
    db: AsyncDatabase = Depends(get_database),
) -> list[RoleResponse]:
    """List all dynamic roles and their permissions."""
    await ensure_default_roles(db)
    docs = await db["roles"].find().sort("name", 1).to_list(length=100)
    return [_to_role_response(d) for d in docs]


@router.post("/roles", response_model=RoleResponse, status_code=status.HTTP_201_CREATED)
async def create_role(
    payload: RoleCreateRequest,
    request: Request,
    actor: UserResponse = Depends(require_permission("roles:manage")),
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> RoleResponse:
    """Create a new dynamic role."""
    await ensure_default_roles(db)
    now = datetime.now(timezone.utc)
    if payload.is_default:
        await db["roles"].update_many({"is_default": True}, {"$set": {"is_default": False}})

    doc = {
        "name": payload.name,
        "description": payload.description.strip(),
        "permissions": payload.permissions,
        "is_default": payload.is_default,
        "is_system": False,
        "created_at": now,
        "updated_at": now,
    }
    try:
        res = await db["roles"].insert_one(doc)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A role with this name already exists",
        ) from exc

    doc["_id"] = res.inserted_id
    await log_audit_event(
        db,
        event_type="rbac_role_created",
        actor_user_id=actor.id,
        ip_address=get_client_ip(request, settings),
        user_agent=request.headers.get("user-agent", ""),
        success=True,
        details={"role_id": str(res.inserted_id), "name": payload.name},
    )
    return _to_role_response(doc)


@router.patch("/roles/{role_id}", response_model=RoleResponse)
async def update_role(
    role_id: str,
    payload: RoleUpdateRequest,
    request: Request,
    actor: UserResponse = Depends(require_permission("roles:manage")),
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> RoleResponse:
    """Update a role's name, description, permissions, or default flag."""
    oid = ObjectId(role_id) if ObjectId.is_valid(role_id) else role_id
    existing = await db["roles"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found")

    updates: dict = {"updated_at": datetime.now(timezone.utc)}
    if payload.name is not None:
        updates["name"] = payload.name
    if payload.description is not None:
        updates["description"] = payload.description.strip()
    if payload.permissions is not None:
        updates["permissions"] = payload.permissions
    if payload.is_default is not None:
        if payload.is_default:
            await db["roles"].update_many({"is_default": True}, {"$set": {"is_default": False}})
        updates["is_default"] = payload.is_default

    try:
        await db["roles"].update_one({"_id": oid}, {"$set": updates})
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A role with this name already exists",
        ) from exc

    updated = {**existing, **updates}
    await log_audit_event(
        db,
        event_type="rbac_role_updated",
        actor_user_id=actor.id,
        ip_address=get_client_ip(request, settings),
        user_agent=request.headers.get("user-agent", ""),
        success=True,
        details={"role_id": role_id, "updated_fields": list(updates.keys())},
    )
    return _to_role_response(updated)


@router.delete("/roles/{role_id}")
async def delete_role(
    role_id: str,
    request: Request,
    actor: UserResponse = Depends(require_permission("roles:manage")),
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    """Delete a non-system, non-default role that has no assigned users."""
    oid = ObjectId(role_id) if ObjectId.is_valid(role_id) else role_id
    existing = await db["roles"].find_one({"_id": oid})
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found")
    if existing.get("is_system") or existing.get("is_default"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete a system or default role",
        )
    assigned_count = await db["users"].count_documents({"role_id": str(existing["_id"])})
    if assigned_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete a role currently assigned to users",
        )

    await db["roles"].delete_one({"_id": oid})
    await log_audit_event(
        db,
        event_type="rbac_role_deleted",
        actor_user_id=actor.id,
        ip_address=get_client_ip(request, settings),
        user_agent=request.headers.get("user-agent", ""),
        success=True,
        details={"role_id": role_id, "name": existing["name"]},
    )
    return {"deleted": True}


@router.get("/users", response_model=list[AdminUserItem])
async def list_users(
    _actor: UserResponse = Depends(require_permission("users:read")),
    db: AsyncDatabase = Depends(get_database),
) -> list[AdminUserItem]:
    """List users with their assigned roles and account statuses."""
    await ensure_default_roles(db)
    roles = await db["roles"].find().to_list(length=100)
    role_map = {str(r["_id"]): r["name"] for r in roles}
    user_docs = (
        await db["users"]
        .find({}, {"password_hash": 0, "password_history": 0})
        .sort("created_at", -1)
        .to_list(length=200)
    )

    items: list[AdminUserItem] = []
    for u in user_docs:
        rid = str(u.get("role_id") or "")
        rname = role_map.get(rid, str(u.get("role") or "unassigned"))
        items.append(
            AdminUserItem(
                id=str(u["_id"]),
                email=u["email"],
                role_id=rid,
                role_name=rname,
                status=u.get("status", "active"),
                failed_login_attempts=int(u.get("failed_login_attempts", 0)),
                locked_until=u.get("locked_until"),
                created_at=u.get("created_at"),
                last_login_at=u.get("last_login_at"),
            )
        )
    return items


@router.patch("/users/{user_id}", response_model=AdminUserItem)
async def update_user_access(
    user_id: str,
    payload: AdminUserUpdateRequest,
    request: Request,
    actor: UserResponse = Depends(require_permission("users:manage")),
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> AdminUserItem:
    """Update a user's assigned role, account status, or lockout state."""
    uid_query = ObjectId(user_id) if ObjectId.is_valid(user_id) else user_id
    target = await db["users"].find_one({"_id": uid_query})
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if str(target["_id"]) == actor.id and payload.status == "suspended":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot suspend your own account",
        )

    now = datetime.now(timezone.utc)
    updates: dict = {"updated_at": now}
    revoke_sessions = False
    bump_token_version = False
    new_role_name: Optional[str] = None

    if payload.role_id is not None:
        roid = ObjectId(payload.role_id) if ObjectId.is_valid(payload.role_id) else payload.role_id
        role_doc = await db["roles"].find_one({"_id": roid})
        if role_doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found")
        if str(target["_id"]) == actor.id and "users:manage" not in role_doc.get("permissions", []):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You cannot remove your own user-management permissions",
            )
        updates["role_id"] = str(role_doc["_id"])
        new_role_name = role_doc["name"]
        bump_token_version = True

    if payload.status is not None:
        updates["status"] = payload.status
        if payload.status == "suspended":
            revoke_sessions = True
            bump_token_version = True

    if payload.unlock:
        updates["failed_login_attempts"] = 0
        updates["locked_until"] = None

    update_op: dict = {"$set": updates}
    if bump_token_version:
        update_op["$inc"] = {"token_version": 1}

    await db["users"].update_one({"_id": target["_id"]}, update_op)
    if revoke_sessions:
        await revoke_all_user_sessions(db, str(target["_id"]), reason="account_suspended")

    updated = await db["users"].find_one({"_id": target["_id"]})
    assert updated is not None
    if new_role_name is None:
        rid = str(updated.get("role_id") or "")
        roid = ObjectId(rid) if ObjectId.is_valid(rid) else rid
        rdoc = await db["roles"].find_one({"_id": roid}) if rid else None
        new_role_name = rdoc["name"] if rdoc else str(updated.get("role") or "unassigned")

    await log_audit_event(
        db,
        event_type="admin_user_access_updated",
        actor_user_id=actor.id,
        target_user_id=str(target["_id"]),
        ip_address=get_client_ip(request, settings),
        user_agent=request.headers.get("user-agent", ""),
        success=True,
        details={
            "role_id": updates.get("role_id"),
            "status": updates.get("status"),
            "unlock": payload.unlock,
        },
    )
    return AdminUserItem(
        id=str(updated["_id"]),
        email=updated["email"],
        role_id=str(updated.get("role_id") or ""),
        role_name=new_role_name,
        status=updated.get("status", "active"),
        failed_login_attempts=int(updated.get("failed_login_attempts", 0)),
        locked_until=updated.get("locked_until"),
        created_at=updated.get("created_at"),
        last_login_at=updated.get("last_login_at"),
    )


@router.get("/password-resets", response_model=list[PasswordResetRequestItem])
async def list_password_resets(
    _actor: UserResponse = Depends(require_permission("users:manage")),
    db: AsyncDatabase = Depends(get_database),
) -> list[PasswordResetRequestItem]:
    """List administrator-assisted password reset requests."""
    docs = await db["password_resets"].find().sort("created_at", -1).to_list(length=100)
    return [
        PasswordResetRequestItem(
            id=str(d["_id"]),
            user_id=d["user_id"],
            user_email=d["user_email"],
            status=d["status"],
            requested_ip=d.get("requested_ip", "unknown"),
            created_at=d["created_at"],
            expires_at=d.get("expires_at"),
            approved_by=d.get("approved_by"),
            completed_at=d.get("completed_at"),
        )
        for d in docs
    ]


@router.post("/password-resets/{reset_id}/approve", response_model=PasswordResetApproveResponse)
async def approve_password_reset(
    reset_id: str,
    request: Request,
    actor: UserResponse = Depends(require_permission("users:manage")),
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> PasswordResetApproveResponse:
    """Approve a pending password reset request and issue a one-time reset token."""
    oid = ObjectId(reset_id) if ObjectId.is_valid(reset_id) else reset_id
    doc = await db["password_resets"].find_one({"_id": oid})
    if doc is None or doc.get("status") != "pending":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pending password reset request not found",
        )

    raw_token = secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.password_reset_expire_minutes)
    await db["password_resets"].update_one(
        {"_id": oid},
        {
            "$set": {
                "status": "approved",
                "reset_token_hash": hash_token(raw_token),
                "approved_by": actor.id,
                "expires_at": expires_at,
            }
        },
    )
    await log_audit_event(
        db,
        event_type="admin_password_reset_approved",
        actor_user_id=actor.id,
        target_user_id=doc["user_id"],
        ip_address=get_client_ip(request, settings),
        user_agent=request.headers.get("user-agent", ""),
        success=True,
        details={"reset_id": reset_id},
    )
    return PasswordResetApproveResponse(
        id=reset_id,
        user_email=doc["user_email"],
        reset_token=raw_token,
        expires_at=expires_at,
    )


@router.post("/password-resets/{reset_id}/reject")
async def reject_password_reset(
    reset_id: str,
    request: Request,
    actor: UserResponse = Depends(require_permission("users:manage")),
    db: AsyncDatabase = Depends(get_database),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    """Reject a pending password reset request."""
    oid = ObjectId(reset_id) if ObjectId.is_valid(reset_id) else reset_id
    doc = await db["password_resets"].find_one({"_id": oid})
    if doc is None or doc.get("status") != "pending":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pending password reset request not found",
        )

    await db["password_resets"].update_one(
        {"_id": oid}, {"$set": {"status": "rejected", "approved_by": actor.id}}
    )
    await log_audit_event(
        db,
        event_type="admin_password_reset_rejected",
        actor_user_id=actor.id,
        target_user_id=doc["user_id"],
        ip_address=get_client_ip(request, settings),
        user_agent=request.headers.get("user-agent", ""),
        success=True,
        details={"reset_id": reset_id},
    )
    return {"ok": True}


@router.get("/audit-logs", response_model=list[AuditLogItem])
async def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    _actor: UserResponse = Depends(require_permission("audit:read")),
    db: AsyncDatabase = Depends(get_database),
) -> list[AuditLogItem]:
    """Return recent security audit log entries."""
    docs = await db["audit_logs"].find().sort("created_at", -1).limit(limit).to_list(length=limit)
    return [
        AuditLogItem(
            id=str(d["_id"]),
            event_type=d["event_type"],
            actor_user_id=d.get("actor_user_id"),
            target_user_id=d.get("target_user_id"),
            ip_address=d.get("ip_address", "unknown"),
            success=bool(d.get("success", False)),
            details=d.get("details", {}),
            created_at=d["created_at"],
        )
        for d in docs
    ]
