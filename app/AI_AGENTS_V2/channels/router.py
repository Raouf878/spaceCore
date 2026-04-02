"""
Channel Management Router
=========================
API endpoints for linking/unlinking external channels (Telegram, WhatsApp).

Endpoints:
  GET    /v2/channels/status              — list user's linked channels
  POST   /v2/channels/link               — generate one-time link token + deep link
  DELETE /v2/channels/unlink/{channel}   — deactivate a channel link
"""

from typing import Dict
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
import logging

from app.AI_AGENTS_V2.api.deps import get_current_user
from app.AI_AGENTS_V2.channels.linking import (
    generate_link_token,
    get_user_channels,
    unlink_channel,
)
from app.config.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/v2/channels", tags=["Channels"])


class LinkRequest(BaseModel):
    channel_type: str  # "telegram" | "whatsapp"


# ─────────────────────────────────────────────────────────────────────────────

@router.get("/status")
async def channel_status(user: Dict = Depends(get_current_user)):
    """List all channels linked to the authenticated user."""
    channels = await get_user_channels(user["id"])
    return {"channels": channels}


@router.post("/link")
async def link_channel_request(
    body: LinkRequest,
    user: Dict = Depends(get_current_user),
):
    """
    Generate a one-time deep link to connect a channel.
    The returned URL should be opened by the user in their browser/app.
    It expires in channel_link_ttl seconds (default 600).
    """
    supported = ("telegram",)
    if body.channel_type not in supported:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported channel type. Supported: {', '.join(supported)}",
        )

    token = await generate_link_token(user["id"], user.get("email", ""))

    if body.channel_type == "telegram":
        deep_link = f"https://t.me/{settings.telegram_bot_username}?start={token}"
    else:
        raise HTTPException(status_code=400, detail="Channel not yet supported")

    return {
        "deep_link": deep_link,
        "expires_in": settings.channel_link_ttl,
        "channel_type": body.channel_type,
    }


@router.delete("/unlink/{channel_type}")
async def unlink_channel_request(
    channel_type: str,
    user: Dict = Depends(get_current_user),
):
    """Deactivate a linked channel for the authenticated user."""
    success = await unlink_channel(user["id"], channel_type)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to unlink channel")
    return {"success": True, "channel_type": channel_type}
