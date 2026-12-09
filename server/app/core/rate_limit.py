import ipaddress
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Optional

from fastapi import HTTPException, Request, status
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.config import Settings, get_settings


def _is_trusted_proxy(ip_str: str, trusted_entries: list[str]) -> bool:
    if not ip_str or not trusted_entries:
        return False
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    for entry in trusted_entries:
        try:
            if "/" in entry:
                if ip_obj in ipaddress.ip_network(entry, strict=False):
                    return True
            elif ip_obj == ipaddress.ip_address(entry):
                return True
        except ValueError:
            continue
    return False


def get_client_ip(request: Request, settings: Optional[Settings] = None) -> str:
    """Resolve client IP safely, honoring X-Forwarded-For only from trusted proxies."""
    cfg = settings or get_settings()
    peer_ip = request.client.host if request.client and request.client.host else "unknown"
    trusted = cfg.trusted_proxy_list

    if not trusted or not _is_trusted_proxy(peer_ip, trusted):
        return peer_ip

    forwarded_for = request.headers.get("x-forwarded-for", "")
    if not forwarded_for:
        return peer_ip

    # Walk right-to-left: the right-most untrusted IP is the real client IP.
    hops = [h.strip() for h in forwarded_for.split(",") if h.strip()]
    for hop in reversed(hops):
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            continue
        if not _is_trusted_proxy(hop, trusted):
            return hop

    return hops[0] if hops else peer_ip


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str, max_requests: int, window_seconds: int) -> None:
        """Record a request for `key` and raise 429 if limit is exceeded."""
        if max_requests <= 0:
            return

        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= max_requests:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many requests. Please try again later.",
                )

            bucket.append(now)

    def reset(self) -> None:
        """Clear all rate-limit buckets (useful in tests)."""
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()


async def check_rate_limit(
    *,
    key: str,
    max_requests: int,
    window_seconds: int,
    db: Optional[AsyncDatabase] = None,
    settings: Optional[Settings] = None,
) -> None:
    """Enforce rate limit using shared MongoDB store when available, else in-memory."""
    if max_requests <= 0:
        return

    cfg = settings or get_settings()
    if cfg.rate_limit_use_db and db is not None and hasattr(db["rate_limits"], "find_one_and_update"):
        now_epoch = int(time.time())
        window_bucket = now_epoch // max(1, window_seconds)
        doc_id = f"{key}:{window_bucket}"
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=window_seconds + 5)
        try:
            doc = await db["rate_limits"].find_one_and_update(
                {"_id": doc_id},
                {
                    "$inc": {"count": 1},
                    "$setOnInsert": {"expires_at": expires_at},
                },
                upsert=True,
                return_document=ReturnDocument.AFTER,
            )
            if doc and int(doc.get("count", 0)) > max_requests:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many requests. Please try again later.",
                )
            return
        except HTTPException:
            raise
        except Exception:
            # Fall back to in-memory limiter if DB call fails unexpectedly.
            pass

    rate_limiter.check(key=key, max_requests=max_requests, window_seconds=window_seconds)
