"""
Channel Abstraction
===================
Unified message model for multi-channel support.
Currently: web only.
Future: WhatsApp, Telegram.

The agent works with IncomingMessage / OutgoingMessage internally,
and channel adapters handle protocol-specific translation.
"""

from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field
import uuid


class ChannelType(str, Enum):
    WEB = "web"
    WHATSAPP = "whatsapp"
    TELEGRAM = "telegram"


class Attachment(BaseModel):
    """File attachment from any channel."""
    type: str  # "image", "document", "audio"
    url: Optional[str] = None
    base64: Optional[str] = None
    mime_type: str = "application/octet-stream"
    filename: Optional[str] = None


class IncomingMessage(BaseModel):
    """Channel-agnostic incoming message."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    channel: ChannelType = ChannelType.WEB
    user_id: str
    thread_id: Optional[str] = None
    content: str
    attachments: List[Attachment] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=datetime.utcnow)

    # Farm context (optional — set by API layer or channel adapter)
    farm_id: Optional[str] = None


class OutgoingMessage(BaseModel):
    """Channel-agnostic outgoing message."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    channel: ChannelType = ChannelType.WEB
    user_id: str
    thread_id: Optional[str] = None
    content: str
    attachments: List[Attachment] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class ChannelAdapter:
    """
    Base class for channel adapters.

    Subclass this for WhatsApp, Telegram, etc.
    Each adapter translates between channel-specific format
    and IncomingMessage/OutgoingMessage.
    """

    channel_type: ChannelType = ChannelType.WEB

    async def parse_incoming(self, raw: Dict[str, Any]) -> IncomingMessage:
        """Parse raw channel payload into IncomingMessage."""
        raise NotImplementedError

    async def send(self, message: OutgoingMessage) -> bool:
        """Send outgoing message via the channel."""
        raise NotImplementedError


class WebAdapter(ChannelAdapter):
    """Web/API adapter — messages come directly via REST/WebSocket."""

    channel_type = ChannelType.WEB

    async def parse_incoming(self, raw: Dict[str, Any]) -> IncomingMessage:
        return IncomingMessage(
            channel=ChannelType.WEB,
            user_id=raw["user_id"],
            thread_id=raw.get("thread_id"),
            content=raw["message"],
            farm_id=raw.get("farm_id"),
            metadata=raw.get("metadata", {}),
        )

    async def send(self, message: OutgoingMessage) -> bool:
        # Web responses are returned directly from the API endpoint
        return True
