import logging
from datetime import datetime, timezone
from typing import Any, Optional

from pymongo.asynchronous.database import AsyncDatabase

logger = logging.getLogger("policydesk.audit")

_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "new_password",
        "current_password",
        "password_hash",
        "token",
        "access_token",
        "refresh_token",
        "reset_token",
        "csrf_token",
        "cookie",
        "cookies",
        "authorization",
        "secret",
    }
)


def _sanitize_details(details: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not details:
        return {}
    sanitized: dict[str, Any] = {}
    for k, v in details.items():
        if k.lower() in _SENSITIVE_KEYS:
            sanitized[k] = "[REDACTED]"
        elif isinstance(v, dict):
            sanitized[k] = _sanitize_details(v)
        else:
            sanitized[k] = v
    return sanitized


async def log_audit_event(
    db: Optional[AsyncDatabase],
    *,
    event_type: str,
    ip_address: str,
    success: bool,
    actor_user_id: Optional[str] = None,
    target_user_id: Optional[str] = None,
    user_agent: str = "",
    details: Optional[dict[str, Any]] = None,
) -> None:
    """Persist a security audit event without ever logging sensitive credentials."""
    safe_details = _sanitize_details(details)
    now = datetime.now(timezone.utc)
    record = {
        "event_type": event_type,
        "actor_user_id": actor_user_id,
        "target_user_id": target_user_id,
        "ip_address": ip_address,
        "user_agent": user_agent[:256] if user_agent else "",
        "success": success,
        "details": safe_details,
        "created_at": now,
    }
    logger.info(
        "audit event=%s success=%s actor=%s target=%s ip=%s",
        event_type,
        success,
        actor_user_id,
        target_user_id,
        ip_address,
    )
    if db is not None:
        try:
            await db["audit_logs"].insert_one(record)
        except Exception as exc:
            logger.warning("Failed to persist audit log event=%s: %s", event_type, exc)
