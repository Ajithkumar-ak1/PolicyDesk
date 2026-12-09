import argparse
import asyncio
import os
from datetime import datetime, timezone

from pymongo.asynchronous.mongo_client import AsyncMongoClient

from app.config import Settings, get_settings
from app.core.rbac import ensure_default_roles, get_role_by_id_or_name
from app.core.security import hash_password
from app.schemas.auth import validate_password_strength


async def seed_admin(
    email: str,
    password: str,
    role_name: str = "admin",
    settings: Settings | None = None,
) -> str:
    """Idempotently create or promote a privileged user in MongoDB using DB roles.

    Returns 'created' or 'updated'.
    """
    cfg = settings or get_settings()
    if not cfg.mongodb_uri:
        raise ValueError("MONGODB_URI is not configured")

    normalized_email = email.strip().lower()
    validate_password_strength(password)

    client = AsyncMongoClient(cfg.mongodb_uri, serverSelectionTimeoutMS=15000)
    try:
        db = client[cfg.db_name]
        await ensure_default_roles(db)
        role_doc = await get_role_by_id_or_name(db, role_name=role_name)
        if role_doc is None:
            raise ValueError(f"Role '{role_name}' not found in database")

        users = db["users"]
        await users.create_index("email", unique=True)

        existing = await users.find_one({"email": normalized_email})
        password_hash = hash_password(password, settings=cfg)
        now = datetime.now(timezone.utc)

        if existing is None:
            await users.insert_one(
                {
                    "email": normalized_email,
                    "password_hash": password_hash,
                    "password_history": [password_hash],
                    "role_id": str(role_doc["_id"]),
                    "status": "active",
                    "token_version": 0,
                    "failed_login_attempts": 0,
                    "locked_until": None,
                    "created_at": now,
                    "updated_at": now,
                }
            )
            return "created"

        history = list(existing.get("password_history", []))
        await users.update_one(
            {"_id": existing["_id"]},
            {
                "$set": {
                    "password_hash": password_hash,
                    "password_history": [password_hash, *history][: cfg.password_history_count],
                    "role_id": str(role_doc["_id"]),
                    "status": "active",
                    "failed_login_attempts": 0,
                    "locked_until": None,
                    "updated_at": now,
                },
                "$inc": {"token_version": 1},
            },
        )
        return "updated"
    finally:
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed an initial PolicyDesk privileged user.")
    parser.add_argument(
        "--email",
        default=os.getenv("ADMIN_EMAIL", ""),
        help="Admin email address (or set ADMIN_EMAIL).",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("ADMIN_PASSWORD", ""),
        help="Admin password, min 10 chars with upper/lower/digit/special (or set ADMIN_PASSWORD).",
    )
    parser.add_argument(
        "--role",
        default=os.getenv("ADMIN_ROLE", "admin"),
        help="Database role name to assign (default: admin).",
    )
    args = parser.parse_args()

    if not args.email or not args.password:
        raise SystemExit("Provide --email and --password (or ADMIN_EMAIL / ADMIN_PASSWORD).")

    outcome = asyncio.run(seed_admin(args.email, args.password, role_name=args.role))
    print(f"User '{args.email.strip().lower()}' ({args.role}) {outcome}.")


if __name__ == "__main__":
    main()
