"""
Telegram Channel Adapter
========================
Wraps Telegram Bot API calls using httpx.AsyncClient.
Translates between Telegram Update payloads and the internal
IncomingMessage/OutgoingMessage models.
"""

import logging
from typing import Any, Dict, List, Optional

import httpx

from app.AI_AGENTS_V2.core.channel import ChannelAdapter, ChannelType, IncomingMessage

logger = logging.getLogger(__name__)

# Telegram limits a single message to 4096 UTF-16 code units.
_MAX_MESSAGE_LENGTH = 4096


class TelegramAdapter(ChannelAdapter):
    """Adapter for the Telegram Bot API (raw httpx, no third-party library)."""

    channel_type = ChannelType.TELEGRAM
    BASE_URL = "https://api.telegram.org/bot{token}/{method}"

    def __init__(self, token: str) -> None:
        self._token = token
        self._client = httpx.AsyncClient(timeout=30.0)

    def _url(self, method: str) -> str:
        return self.BASE_URL.format(token=self._token, method=method)

    async def send_message(
        self,
        chat_id: str,
        text: str,
        parse_mode: str = "Markdown",
    ) -> bool:
        """
        Send a text message to a Telegram chat.

        Splits messages longer than 4096 characters into multiple parts so
        that every chunk is delivered cleanly. Returns True when all parts
        are sent successfully, False if any part fails.
        """
        chunks = self._split_text(text)
        all_ok = True

        for chunk in chunks:
            payload = {
                "chat_id": chat_id,
                "text": chunk,
                "parse_mode": parse_mode,
            }
            try:
                resp = await self._client.post(self._url("sendMessage"), json=payload)
                data = resp.json()
                if not data.get("ok"):
                    logger.warning(
                        "sendMessage failed for chat_id=%s: %s",
                        chat_id,
                        data.get("description"),
                    )
                    # Retry without parse_mode in case of Markdown parse errors
                    plain_payload = {"chat_id": chat_id, "text": chunk}
                    retry = await self._client.post(
                        self._url("sendMessage"), json=plain_payload
                    )
                    if not retry.json().get("ok"):
                        all_ok = False
            except Exception:
                logger.exception(
                    "send_message HTTP error for chat_id=%s", chat_id
                )
                all_ok = False

        return all_ok

    async def send_inline_keyboard(
        self,
        chat_id: str,
        text: str,
        buttons: List[Dict[str, str]],
        parse_mode: str = "Markdown",
    ) -> bool:
        """
        Send a message with an inline keyboard.

        Each button dict: {"text": "Display Name", "callback_data": "value"}
        Buttons are laid out one per row.
        """
        keyboard = [[btn] for btn in buttons]
        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "reply_markup": {"inline_keyboard": keyboard},
        }
        try:
            resp = await self._client.post(self._url("sendMessage"), json=payload)
            data = resp.json()
            if not data.get("ok"):
                logger.warning(
                    "send_inline_keyboard failed for chat_id=%s: %s",
                    chat_id,
                    data.get("description"),
                )
                return False
            return True
        except Exception:
            logger.exception("send_inline_keyboard HTTP error for chat_id=%s", chat_id)
            return False

    async def answer_callback_query(self, callback_query_id: str, text: str = "") -> None:
        """Acknowledge a callback query (removes the loading spinner on the button)."""
        try:
            await self._client.post(
                self._url("answerCallbackQuery"),
                json={"callback_query_id": callback_query_id, "text": text},
            )
        except Exception:
            logger.debug("answer_callback_query failed (non-critical)")

    async def send_typing(self, chat_id: str) -> None:
        """Send a 'typing…' chat action. Fire-and-forget — errors are swallowed."""
        try:
            await self._client.post(
                self._url("sendChatAction"),
                json={"chat_id": chat_id, "action": "typing"},
            )
        except Exception:
            logger.debug("send_typing failed for chat_id=%s (non-critical)", chat_id)

    async def parse_incoming(self, raw: dict) -> IncomingMessage:
        """
        Parse a Telegram Update dict into an IncomingMessage.

        The user_id field is intentionally left as an empty string here;
        the webhook handler sets it after resolving the channel link.
        """
        message = raw["message"]
        chat_id = str(message["chat"]["id"])
        text = message.get("text", "")

        return IncomingMessage(
            channel=ChannelType.TELEGRAM,
            user_id="",  # resolved by webhook handler via channel_links lookup
            thread_id=f"telegram:{chat_id}",
            content=text,
            metadata={
                "chat_id": chat_id,
                "message_id": message.get("message_id"),
                "from": message.get("from", {}),
            },
        )

    async def send(self, message) -> bool:  # type: ignore[override]
        """Satisfy the ChannelAdapter interface."""
        return await self.send_message(
            chat_id=message.metadata.get("chat_id", ""),
            text=message.content,
        )

    def escape_markdown(self, text: str) -> str:
        """
        Escape characters that have special meaning in basic Telegram Markdown.

        This targets Markdown (not MarkdownV2) so only a small set of
        characters needs escaping: backtick, asterisk, and underscore.
        """
        for ch in ("`", "*", "_"):
            text = text.replace(ch, f"\\{ch}")
        return text

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _split_text(text: str) -> list[str]:
        """
        Split *text* into chunks that are each at most _MAX_MESSAGE_LENGTH
        characters long, breaking on newlines where possible.
        """
        if len(text) <= _MAX_MESSAGE_LENGTH:
            return [text]

        chunks: list[str] = []
        while text:
            if len(text) <= _MAX_MESSAGE_LENGTH:
                chunks.append(text)
                break

            # Try to break on the last newline within the limit
            split_at = text.rfind("\n", 0, _MAX_MESSAGE_LENGTH)
            if split_at == -1:
                # No newline found — hard-split at the limit
                split_at = _MAX_MESSAGE_LENGTH

            chunks.append(text[:split_at])
            text = text[split_at:].lstrip("\n")

        return chunks
