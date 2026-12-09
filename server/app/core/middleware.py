import hmac
from typing import Callable

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import Settings, get_settings
from app.core.rate_limit import _is_trusted_proxy

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_CSRF_EXEMPT_PATHS = frozenset(
    {
        "/auth/login",
        "/auth/register",
        "/auth/password-reset/request",
        "/auth/password-reset/confirm",
    }
)


class SecurityMiddleware(BaseHTTPMiddleware):
    """Enforce HTTPS (in production), payload limits, CSRF protection, and security headers."""

    def __init__(self, app, settings_provider: Callable[[], Settings] = get_settings) -> None:
        super().__init__(app)
        self._settings_provider = settings_provider

    async def dispatch(self, request: Request, call_next) -> Response:
        # Resolve settings via app dependency override if present (supports unit tests).
        override = request.app.dependency_overrides.get(get_settings)
        settings = override() if override is not None else self._settings_provider()

        # 1. HTTPS enforcement in production (allow /health for internal probes)
        if settings.resolved_enforce_https and request.url.path != "/health":
            proto = request.url.scheme
            peer_ip = request.client.host if request.client else ""
            if _is_trusted_proxy(peer_ip, settings.trusted_proxy_list):
                proto = request.headers.get("x-forwarded-proto", proto).split(",")[0].strip()
            if proto.lower() != "https":
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"detail": "HTTPS is required"},
                )

        # 2. Request payload size limit (non-multipart)
        content_type = request.headers.get("content-type", "")
        content_length = request.headers.get("content-length")
        if content_length and not content_type.lower().startswith("multipart/form-data"):
            try:
                if int(content_length) > settings.max_request_body_bytes:
                    return JSONResponse(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        content={"detail": "Request payload too large"},
                    )
            except ValueError:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content={"detail": "Invalid Content-Length header"},
                )

        # 3. CSRF Double-Submit Cookie check for cookie-authenticated unsafe requests
        if request.method in _UNSAFE_METHODS and request.url.path not in _CSRF_EXEMPT_PATHS:
            has_auth_cookie = bool(
                request.cookies.get(settings.access_cookie_name)
                or request.cookies.get(settings.refresh_cookie_name)
            )
            has_bearer = request.headers.get("authorization", "").lower().startswith("bearer ")
            if has_auth_cookie or (not has_bearer and request.url.path in {"/auth/refresh", "/auth/logout"}):
                csrf_cookie = request.cookies.get(settings.csrf_cookie_name, "")
                csrf_header = request.headers.get(settings.csrf_header_name, "")
                if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content={"detail": "CSRF validation failed"},
                    )

        response = await call_next(request)

        # 4. Security headers
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; object-src 'self' blob:; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'",
        )
        if settings.resolved_enforce_https or request.url.scheme == "https":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        if request.url.path.startswith("/auth"):
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("Pragma", "no-cache")

        return response
