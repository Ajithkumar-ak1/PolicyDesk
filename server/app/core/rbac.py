from datetime import datetime, timezone
from typing import Optional

from bson import ObjectId
from fastapi import HTTPException, status
from pymongo.asynchronous.database import AsyncDatabase

from app.schemas.auth import UserResponse

# Bootstrap definitions used only when the `roles` collection is completely empty.
_BOOTSTRAP_ROLES = [
    {
        "name": "user",
        "description": "Standard authenticated user",
        "permissions": [
            "chat:ask",
            "queries:read_own",
            "queries:feedback_own",
            "documents:read",
            "account:manage_own",
        ],
        "is_default": True,
        "is_system": True,
    },
    {
        "name": "admin",
        "description": "System administrator with full access",
        "permissions": [
            "chat:ask",
            "queries:read_own",
            "queries:feedback_own",
            "documents:read",
            "documents:write",
            "tickets:read",
            "tickets:write",
            "admin:stats",
            "admin:ping",
            "users:read",
            "users:manage",
            "roles:read",
            "roles:manage",
            "audit:read",
            "account:manage_own",
        ],
        "is_default": False,
        "is_system": True,
    },
]


async def ensure_default_roles(db: AsyncDatabase) -> None:
    """Seed initial roles into the database if the roles collection is empty."""
    roles = db["roles"]
    existing = await roles.find_one({})
    if existing is not None:
        return

    now = datetime.now(timezone.utc)
    for role_def in _BOOTSTRAP_ROLES:
        await roles.insert_one(
            {
                **role_def,
                "permissions": list(role_def["permissions"]),
                "created_at": now,
                "updated_at": now,
            }
        )


async def get_default_role(db: AsyncDatabase) -> dict:
    """Fetch the database-configured default role for new registrations."""
    await ensure_default_roles(db)
    role_doc = await db["roles"].find_one({"is_default": True})
    if role_doc is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No default role is configured",
        )
    return role_doc


async def get_role_by_id_or_name(
    db: AsyncDatabase, *, role_id: Optional[str] = None, role_name: Optional[str] = None
) -> Optional[dict]:
    """Look up a role document by its ID or name."""
    roles = db["roles"]
    if role_id:
        oid = ObjectId(role_id) if ObjectId.is_valid(role_id) else role_id
        doc = await roles.find_one({"_id": oid})
        if doc is not None:
            return doc
    if role_name:
        return await roles.find_one({"name": role_name.strip().lower()})
    return None


async def resolve_user_response(db: AsyncDatabase, user_doc: dict) -> UserResponse:
    """Build a UserResponse with live role and permissions from the database."""
    await ensure_default_roles(db)
    role_doc = await get_role_by_id_or_name(
        db,
        role_id=str(user_doc["role_id"]) if user_doc.get("role_id") else None,
        role_name=user_doc.get("role"),
    )
    if role_doc is None:
        role_name = str(user_doc.get("role") or "unassigned")
        role_id = str(user_doc.get("role_id") or "")
        permissions: list[str] = []
    else:
        role_id = str(role_doc["_id"])
        role_name = str(role_doc["name"])
        permissions = sorted({str(p) for p in role_doc.get("permissions", [])})

    return UserResponse(
        id=str(user_doc["_id"]),
        email=user_doc["email"],
        role_id=role_id,
        role_name=role_name,
        permissions=permissions,
        status=user_doc.get("status", "active"),
    )
