"""
Channel Linking
===============
Manages the one-time opaque token flow that links a Telegram/WhatsApp account
to a SpaceCore user account.

Flow:
  1. Web user calls POST /v2/channels/link → generate_link_token() → deep link
  2. User opens deep link → bot receives /start {token}
  3. Bot calls verify_link_token() → get user_id + email
  4. Bot calls link_channel() → insert channel_links row
  5. Subsequent messages → get_linked_user() → resolve user_id
"""

import json
import logging
import secrets
from datetime import datetime, timezone
from typing import Optional

from app.database.database import supabase
from app.redis.agent_redis_client import agent_redis_client as redis_client
from app.config.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

TABLE = "channel_links"


# ─────────────────────────────────────────────────────────────────────────────
# Token helpers
# ─────────────────────────────────────────────────────────────────────────────

def _token_key(token: str) -> str:
    return f"channel_link:{token}"


async def generate_link_token(user_id: str, user_email: str) -> str:
    """
    Generate a cryptographically strong one-time token.
    Stored in Redis with TTL=channel_link_ttl (default 600s).
    Returns the raw token string.
    """
    token = secrets.token_urlsafe(32)
    payload = json.dumps({
        "user_id": user_id,
        "email": user_email,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    try:
        await redis_client.set(_token_key(token), payload, ex=settings.channel_link_ttl)
    except Exception:
        logger.error("generate_link_token: Redis SET failed", exc_info=True)
        raise
    return token


async def verify_link_token(token: str) -> Optional[dict]:
    """
    Verify and consume a link token (single-use).
    Deletes the token immediately on first lookup — valid or not.
    Returns {"user_id": ..., "email": ...} if valid, None otherwise.
    """
    key = _token_key(token)
    try:
        raw = await redis_client.get(key)
        # Burn the token regardless — prevents brute-force reuse
        await redis_client.delete(key)
        if raw is None:
            return None
        data = json.loads(raw)
        return {"user_id": data["user_id"], "email": data["email"]}
    except Exception:
        logger.error("verify_link_token: Redis error", exc_info=True)
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Channel links CRUD
# ─────────────────────────────────────────────────────────────────────────────

async def link_channel(
    user_id: str,
    channel_type: str,
    channel_user_id: str,
    email: str,
) -> bool:
    """
    Insert or update a channel_links row.
    On conflict (channel_type, channel_user_id): reassigns to new user and reactivates.
    Returns True on success.
    """
    try:
        loop = __import__("asyncio").get_event_loop()
        data = {
            "user_id": user_id,
            "channel_type": channel_type,
            "channel_user_id": channel_user_id,
            "is_active": True,
            "linked_at": datetime.now(timezone.utc).isoformat(),
            "metadata": {"email": mask_email(email)},
        }
        await loop.run_in_executor(
            None,
            lambda: (
                supabase.table(TABLE)
                .upsert(data, on_conflict="channel_type,channel_user_id")
                .execute()
            ),
        )
        return True
    except Exception:
        logger.error("link_channel: Supabase error", exc_info=True)
        return False


async def get_linked_user(channel_type: str, channel_user_id: str) -> Optional[dict]:
    """
    Look up channel_links by (channel_type, channel_user_id) where is_active=True.
    Returns {"user_id": ..., "email": ...} or None.
    """
    try:
        loop = __import__("asyncio").get_event_loop()
        result = await loop.run_in_executor(
            None,
            lambda: (
                supabase.table(TABLE)
                .select("user_id, metadata")
                .eq("channel_type", channel_type)
                .eq("channel_user_id", channel_user_id)
                .eq("is_active", True)
                .limit(1)
                .execute()
            ),
        )
        if not result.data:
            return None
        row = result.data[0]
        return {
            "user_id": row["user_id"],
            "email": row.get("metadata", {}).get("email", ""),
        }
    except Exception:
        logger.error("get_linked_user: Supabase error", exc_info=True)
        return None


async def get_user_channels(user_id: str) -> list:
    """
    Return all active channel_links for a user.
    Each item: {"channel_type": ..., "linked_at": ..., "last_active": ...}
    """
    try:
        loop = __import__("asyncio").get_event_loop()
        result = await loop.run_in_executor(
            None,
            lambda: (
                supabase.table(TABLE)
                .select("channel_type, linked_at, last_active")
                .eq("user_id", user_id)
                .eq("is_active", True)
                .execute()
            ),
        )
        return result.data or []
    except Exception:
        logger.error("get_user_channels: Supabase error", exc_info=True)
        return []


async def unlink_channel(user_id: str, channel_type: str) -> bool:
    """
    Deactivate all channel_links rows for (user_id, channel_type).
    Returns True on success.
    """
    try:
        loop = __import__("asyncio").get_event_loop()
        await loop.run_in_executor(
            None,
            lambda: (
                supabase.table(TABLE)
                .update({"is_active": False})
                .eq("user_id", user_id)
                .eq("channel_type", channel_type)
                .execute()
            ),
        )
        return True
    except Exception:
        logger.error("unlink_channel: Supabase error", exc_info=True)
        return False


async def update_last_active(channel_type: str, channel_user_id: str) -> None:
    """
    Update last_active timestamp. Safe to fire-and-forget.
    """
    try:
        loop = __import__("asyncio").get_event_loop()
        await loop.run_in_executor(
            None,
            lambda: (
                supabase.table(TABLE)
                .update({"last_active": datetime.now(timezone.utc).isoformat()})
                .eq("channel_type", channel_type)
                .eq("channel_user_id", channel_user_id)
                .execute()
            ),
        )
    except Exception:
        logger.warning("update_last_active: Supabase error (non-critical)", exc_info=True)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def mask_email(email: str) -> str:
    """
    Mask email for display: farmer@example.com → f*****r@example.com
    Shows first and last char of the local part.
    """
    if not email or "@" not in email:
        return email
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        return f"{local[0]}*@{domain}"
    masked = local[0] + "*" * (len(local) - 2) + local[-1]
    return f"{masked}@{domain}"
