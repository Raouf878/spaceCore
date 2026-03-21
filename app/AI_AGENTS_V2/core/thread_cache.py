"""
Redis-based hot cache for active conversation thread state (L1 persistence layer).

Stores serialized thread state in Redis with a configurable TTL so that
in-flight conversations can be resumed quickly without hitting the database.
All Redis failures are swallowed and logged — this layer must never crash a request.
"""

import json
import logging
from typing import Any, Dict, Optional

from app.redis.agent_redis_client import agent_redis_client as redis_client
from app.AI_AGENTS_V2.config import agent_config

logger = logging.getLogger(__name__)


def _key(thread_id: str) -> str:
    return f"thread:{thread_id}:state"


class ThreadStateCache:
    """Thin async wrapper around Redis GET/SET for thread state."""

    async def get(self, thread_id: str) -> Optional[Dict[str, Any]]:
        """Return cached thread state, or None on miss / error."""
        try:
            raw = await redis_client.get(_key(thread_id))
            if raw is None:
                return None
            return json.loads(raw)
        except Exception:
            logger.warning("thread_cache GET failed for %s", thread_id, exc_info=True)
            return None

    async def set(self, thread_id: str, state: Dict[str, Any]) -> None:
        """Persist thread state with TTL. Fire-and-forget — errors are swallowed."""
        try:
            payload = json.dumps(state, default=str, ensure_ascii=False)
            await redis_client.set(
                _key(thread_id),
                payload,
                ex=agent_config.redis_thread_ttl,
            )
        except Exception:
            logger.warning("thread_cache SET failed for %s", thread_id, exc_info=True)

    async def delete(self, thread_id: str) -> None:
        """Remove thread state from cache."""
        try:
            await redis_client.delete(_key(thread_id))
        except Exception:
            logger.warning("thread_cache DELETE failed for %s", thread_id, exc_info=True)

    async def health_check(self) -> bool:
        """Return True if Redis is reachable, False otherwise. Never raises."""
        try:
            return await redis_client.ping()
        except Exception:
            logger.warning("thread_cache health_check failed", exc_info=True)
            return False


thread_cache = ThreadStateCache()
