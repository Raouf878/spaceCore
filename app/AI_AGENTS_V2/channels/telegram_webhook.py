"""
Telegram Webhook Handler
========================
FastAPI router that receives Telegram Update POSTs and routes them
through the V2 agent orchestrator.

Mount this router in your main app with:

    app.include_router(telegram_router)
"""

import asyncio
import hmac
import logging
from typing import Any, Dict

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.AI_AGENTS_V2.agents.orchestrator import orchestrator
from app.AI_AGENTS_V2.channels.linking import (
    get_linked_user,
    link_channel,
    mask_email,
    unlink_channel,
    update_last_active,
    verify_link_token,
)
from app.AI_AGENTS_V2.channels.telegram_adapter import TelegramAdapter
from app.AI_AGENTS_V2.models.messages import ChatRequest
from app.config.config import get_settings
from app.redis.agent_redis_client import agent_redis_client as redis_client

logger = logging.getLogger(__name__)

settings = get_settings()

# Module-level singleton — one shared httpx client for all requests.
telegram_adapter = TelegramAdapter(token=settings.telegram_bot_token)

router = APIRouter(prefix="/v2/channels/telegram", tags=["Telegram"])

# Default rate limit if the config field is absent.
_DEFAULT_RATE_LIMIT = 20


def _rate_limit_value() -> int:
    return getattr(settings, "telegram_rate_limit", _DEFAULT_RATE_LIMIT)


# ─────────────────────────────────────────────────────────────────────────────
# Webhook endpoint
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/webhook")
async def telegram_webhook(request: Request) -> JSONResponse:
    """
    Receive and process a Telegram Update.

    Always returns HTTP 200 — Telegram retries any non-200 response, which
    would create duplicate processing.  All error handling is internal.
    """
    # ------------------------------------------------------------------
    # 1. Verify the secret token header
    # ------------------------------------------------------------------
    secret: str = getattr(settings, "telegram_webhook_secret", "") or ""
    incoming_token = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")

    if secret and not hmac.compare_digest(incoming_token, secret):
        # Return 200 so attackers learn nothing about the endpoint.
        logger.warning("Telegram webhook: invalid secret token — ignoring update")
        return JSONResponse({"ok": True})

    # ------------------------------------------------------------------
    # 2. Parse request body
    # ------------------------------------------------------------------
    try:
        update: Dict[str, Any] = await request.json()
    except Exception:
        logger.warning("Telegram webhook: failed to parse JSON body")
        return JSONResponse({"ok": True})

    # ------------------------------------------------------------------
    # 3. Extract message fields; ignore non-message updates
    # ------------------------------------------------------------------
    if "message" not in update:
        return JSONResponse({"ok": True})

    message = update["message"]
    text: str = message.get("text", "")
    chat_id = str(message["chat"]["id"])
    # message_id reserved for future use (e.g. reply threading)

    if not text:
        # Photo-only or sticker-only messages — not supported yet.
        return JSONResponse({"ok": True})

    # ------------------------------------------------------------------
    # 4. Rate limiting
    # ------------------------------------------------------------------
    rate_key = f"rate:telegram:{chat_id}"
    try:
        count = await redis_client.incr(rate_key)
        if count == 1:
            # First hit in this window — set a 60-second TTL.
            await redis_client.expire(rate_key, 60)
        if count > _rate_limit_value():
            await telegram_adapter.send_message(
                chat_id,
                "Please slow down. Too many messages per minute.",
            )
            return JSONResponse({"ok": True})
    except Exception:
        # Redis unavailable — allow the request through rather than blocking users.
        logger.warning("Rate-limit Redis check failed for chat_id=%s", chat_id)

    # ------------------------------------------------------------------
    # 5. Handle bot commands
    # ------------------------------------------------------------------
    if text.startswith("/"):
        await _handle_command(chat_id, text)
        return JSONResponse({"ok": True})

    # ------------------------------------------------------------------
    # 6. Regular message — requires a linked account
    # ------------------------------------------------------------------
    try:
        user = await get_linked_user("telegram", chat_id)
    except Exception:
        logger.exception("get_linked_user failed for chat_id=%s", chat_id)
        user = None

    if user is None:
        await telegram_adapter.send_message(
            chat_id,
            "Please link your SpaceCore account first. "
            "Go to SpaceCore web app → Settings → Connect Telegram.",
        )
        return JSONResponse({"ok": True})

    asyncio.create_task(_fire_last_active(chat_id))

    await telegram_adapter.send_typing(chat_id)

    thread_id = f"telegram:{chat_id}"

    chat_request = ChatRequest(
        message=text,
        user_id=user["user_id"],
        thread_id=thread_id,
        metadata={"channel": "telegram", "chat_id": chat_id},
    )

    try:
        response = await orchestrator.process(chat_request)
        await telegram_adapter.send_message(chat_id, response.response)
    except Exception:
        logger.exception("Telegram agent error for chat_id=%s", chat_id)
        await telegram_adapter.send_message(
            chat_id,
            "Sorry, I encountered an error. Please try again.",
        )

    return JSONResponse({"ok": True})


# ─────────────────────────────────────────────────────────────────────────────
# Command dispatcher
# ─────────────────────────────────────────────────────────────────────────────

async def _handle_command(chat_id: str, text: str) -> None:
    """Route a /command to its handler.  Errors are caught and logged."""
    try:
        parts = text.split()
        command = parts[0].lower()

        if command == "/start":
            await _cmd_start(chat_id, parts)
        elif command == "/unlink":
            await _cmd_unlink(chat_id)
        elif command == "/help":
            await _cmd_help(chat_id)
        elif command == "/status":
            await _cmd_status(chat_id)
        else:
            await telegram_adapter.send_message(
                chat_id,
                "Unknown command. Send /help to see available commands.",
            )
    except Exception:
        logger.exception("Command handler error for chat_id=%s text=%r", chat_id, text)
        await telegram_adapter.send_message(
            chat_id,
            "Something went wrong processing your command. Please try again.",
        )


async def _cmd_start(chat_id: str, parts: list[str]) -> None:
    token = parts[1] if len(parts) > 1 else None

    if not token:
        await telegram_adapter.send_message(
            chat_id,
            "Send `/start {token}` from the SpaceCore web app to link your account.",
        )
        return

    data = await verify_link_token(token)
    if data is None:
        await telegram_adapter.send_message(
            chat_id,
            "This link has expired or is invalid. Please generate a new one from SpaceCore.",
        )
        return

    success = await link_channel(data["user_id"], "telegram", chat_id, data["email"])
    if success:
        await telegram_adapter.send_message(
            chat_id,
            f"✓ Linked to {mask_email(data['email'])}!\n\n"
            "You can now chat with your farm agent directly here.",
        )
    else:
        await telegram_adapter.send_message(
            chat_id,
            "Something went wrong. Please try again.",
        )


async def _cmd_unlink(chat_id: str) -> None:
    user = await get_linked_user("telegram", chat_id)
    if user is None:
        await telegram_adapter.send_message(chat_id, "No account linked.")
        return

    await unlink_channel(user["user_id"], "telegram")
    await telegram_adapter.send_message(
        chat_id,
        "Account unlinked. Use /start to link again.",
    )


async def _cmd_help(chat_id: str) -> None:
    help_text = (
        "*SpaceCore Farm Assistant*\n\n"
        "Available commands:\n"
        "/start `{token}` — link your SpaceCore account\n"
        "/status — check your linked account\n"
        "/unlink — disconnect your account\n"
        "/help — show this message\n\n"
        "Once linked, just send a message and your farm agent will respond."
    )
    await telegram_adapter.send_message(chat_id, help_text)


async def _cmd_status(chat_id: str) -> None:
    user = await get_linked_user("telegram", chat_id)
    if user is None:
        await telegram_adapter.send_message(
            chat_id,
            "No account linked. Use `/start {token}` from SpaceCore.",
        )
    else:
        await telegram_adapter.send_message(
            chat_id,
            f"Linked to {mask_email(user['email'])}",
        )


# ─────────────────────────────────────────────────────────────────────────────
# Fire-and-forget helpers
# ─────────────────────────────────────────────────────────────────────────────

async def _fire_last_active(chat_id: str) -> None:
    """Update the last-active timestamp; swallow all errors."""
    try:
        await update_last_active("telegram", chat_id)
    except Exception:
        logger.debug("update_last_active failed for chat_id=%s (non-critical)", chat_id)
