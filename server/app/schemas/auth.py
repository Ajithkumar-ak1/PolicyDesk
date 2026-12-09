import re
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

UserStatus = Literal["active", "suspended"]
PasswordResetStatus = Literal["pending", "approved", "completed", "rejected", "expired"]

_SPECIAL_CHAR_RE = re.compile(r"[^A-Za-z0-9\s]")


def validate_password_strength(password: str) -> str:
    """Enforce production password strength requirements."""
    if len(password) < 10:
        raise ValueError("Password must be at least 10 characters long")
    if len(password) > 128:
        raise ValueError("Password must not exceed 128 characters")
    if not any(c.isupper() for c in password):
        raise ValueError("Password must include at least one uppercase letter")
    if not any(c.islower() for c in password):
        raise ValueError("Password must include at least one lowercase letter")
    if not any(c.isdigit() for c in password):
        raise ValueError("Password must include at least one digit")
    if not _SPECIAL_CHAR_RE.search(password):
        raise ValueError("Password must include at least one special character")
    return password


class RegisterRequest(BaseModel):
    """Payload for public user registration (role is assigned dynamically from DB default)."""

    email: EmailStr
    password: str = Field(min_length=10, max_length=128)

    @field_validator("password")
    @classmethod
    def check_password_strength(cls, v: str) -> str:
        return validate_password_strength(v)


class LoginRequest(BaseModel):
    """Payload for user login."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    """Payload for authenticated password change."""

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)

    @field_validator("new_password")
    @classmethod
    def check_password_strength(cls, v: str) -> str:
        return validate_password_strength(v)


class PasswordResetRequestCreate(BaseModel):
    """Payload to request an administrator-assisted password reset."""

    email: EmailStr


class PasswordResetConfirm(BaseModel):
    """Payload to complete an approved administrator-assisted password reset."""

    email: EmailStr
    reset_token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=10, max_length=128)

    @field_validator("new_password")
    @classmethod
    def check_password_strength(cls, v: str) -> str:
        return validate_password_strength(v)


class UserResponse(BaseModel):
    """Public representation of an authenticated user with live DB permissions."""

    id: str
    email: EmailStr
    role_id: str
    role_name: str
    permissions: list[str]
    status: UserStatus = "active"


class AuthSessionResponse(BaseModel):
    """Response returned after cookie-based authentication."""

    user: UserResponse


class TokenPayload(BaseModel):
    """Validated claims decoded from a JWT access token."""

    sub: str
    jti: str
    token_version: int
    iss: str
    aud: str
    iat: int
    exp: int


class SessionItem(BaseModel):
    """Active session metadata returned to the user."""

    id: str
    ip_address: str
    user_agent: str
    created_at: datetime
    last_used_at: datetime
    expires_at: datetime
    is_current: bool = False


class RoleCreateRequest(BaseModel):
    """Payload to create a dynamic role."""

    name: str = Field(min_length=2, max_length=50)
    description: str = Field(default="", max_length=200)
    permissions: list[str] = Field(default_factory=list)
    is_default: bool = False

    @field_validator("name")
    @classmethod
    def normalize_name(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", cleaned):
            raise ValueError("Role name must contain only lowercase letters, digits, '-' or '_'")
        return cleaned

    @field_validator("permissions")
    @classmethod
    def normalize_permissions(cls, v: list[str]) -> list[str]:
        return sorted({p.strip().lower() for p in v if p.strip()})


class RoleUpdateRequest(BaseModel):
    """Payload to update a dynamic role."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=50)
    description: Optional[str] = Field(default=None, max_length=200)
    permissions: Optional[list[str]] = None
    is_default: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", cleaned):
            raise ValueError("Role name must contain only lowercase letters, digits, '-' or '_'")
        return cleaned

    @field_validator("permissions")
    @classmethod
    def normalize_permissions(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is None:
            return None
        return sorted({p.strip().lower() for p in v if p.strip()})


class RoleResponse(BaseModel):
    """Dynamic role representation."""

    id: str
    name: str
    description: str
    permissions: list[str]
    is_default: bool
    is_system: bool = False


class AdminUserItem(BaseModel):
    """User record shown in admin access management."""

    id: str
    email: EmailStr
    role_id: str
    role_name: str
    status: UserStatus
    failed_login_attempts: int = 0
    locked_until: Optional[datetime] = None
    created_at: Optional[datetime] = None
    last_login_at: Optional[datetime] = None


class AdminUserUpdateRequest(BaseModel):
    """Payload for admin to update a user's role or status."""

    role_id: Optional[str] = None
    status: Optional[UserStatus] = None
    unlock: bool = False


class PasswordResetRequestItem(BaseModel):
    """Password reset request visible to authorized admins."""

    id: str
    user_id: str
    user_email: EmailStr
    status: PasswordResetStatus
    requested_ip: str
    created_at: datetime
    expires_at: Optional[datetime] = None
    approved_by: Optional[str] = None
    completed_at: Optional[datetime] = None


class PasswordResetApproveResponse(BaseModel):
    """One-time reset token returned to an authorized admin upon approval."""

    id: str
    user_email: EmailStr
    reset_token: str
    expires_at: datetime


class AuditLogItem(BaseModel):
    """Security audit log entry."""

    id: str
    event_type: str
    actor_user_id: Optional[str] = None
    target_user_id: Optional[str] = None
    ip_address: str
    success: bool
    details: dict
    created_at: datetime
