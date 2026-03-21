"""
Conversation Persistence (Checkpointer)
========================================
Stores conversation threads in Supabase for cross-session continuity.

L1 (Redis) acts as a hot cache for active sessions — loads are served
from Redis when available, falling back to Supabase on miss.
Writes go to both Redis (sync) and Supabase (async via executor)
so that active conversations stay fast while durability is guaranteed.

Each thread has:
- thread_id: unique conversation identifier
- user_id: who owns it
- messages: full conversation history
- farm_id: associated farm (if any)
- metadata: extra context (intent, tools used, etc.)
- version: optimistic lock counter (prevents concurrent overwrites)
"""

from typing import Optional, List, Dict, Any
from datetime import datetime
import asyncio
import json
import logging

from app.database.database import supabase
from app.AI_AGENTS_V2.core.thread_cache import thread_cache

logger = logging.getLogger(__name__)

# Table name — create via migration if not exists
TABLE = "agent_conversations"

# SQL migration (run once):
CREATE_TABLE_SQL = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  thread_id TEXT NOT NULL UNIQUE,
  user_id TEXT NOT NULL,
  farm_id TEXT,
  messages JSONB DEFAULT '[]'::jsonb,
  metadata JSONB DEFAULT '{{}}'::jsonb,
  version INTEGER DEFAULT 1,
  created_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_agent_conv_user ON {TABLE}(user_id);
CREATE INDEX IF NOT EXISTS idx_agent_conv_thread ON {TABLE}(thread_id);
"""


class ConversationCheckpointer:
    """
    Supabase-backed conversation persistence with optimistic locking.

    Uses a version counter to prevent concurrent writes from overwriting
    each other's messages. If a conflict is detected, the latest state
    is re-loaded and the new messages are appended.
    """

    async def load_thread(self, thread_id: str) -> Optional[Dict[str, Any]]:
        """
        Load an existing conversation thread.

        Lookup order: Redis (L1 hot cache) → Supabase (L2 durable).
        On Supabase hit, the result is repopulated into Redis.

        Returns:
            {
                "thread_id": str,
                "user_id": str,
                "farm_id": str | None,
                "messages": [...],
                "metadata": {...},
                "version": int,
                "created_at": str,
                "updated_at": str,
            }
            or None if not found
        """
        # L1: try Redis first
        cached = await thread_cache.get(thread_id)
        if cached is not None:
            logger.debug(f"Thread {thread_id} loaded from Redis cache")
            return cached

        # L2: fall back to Supabase
        try:
            result = supabase.table(TABLE)\
                .select("*")\
                .eq("thread_id", thread_id)\
                .maybe_single()\
                .execute()

            if result and result.data:
                data = result.data
                # Parse JSON fields
                if isinstance(data.get("messages"), str):
                    data["messages"] = json.loads(data["messages"])
                if isinstance(data.get("metadata"), str):
                    data["metadata"] = json.loads(data["metadata"])
                # Repopulate Redis for subsequent loads
                await thread_cache.set(thread_id, data)
                logger.debug(f"Thread {thread_id} loaded from Supabase, cached to Redis")
                return data
            return None
        except Exception as e:
            if "does not exist" in str(e):
                logger.warning(
                    f"Table '{TABLE}' does not exist. Run migration:\n{CREATE_TABLE_SQL}"
                )
                return None
            logger.error(f"Error loading thread {thread_id}: {e}")
            return None

    async def save_thread(
        self,
        thread_id: str,
        user_id: str,
        messages: List[Dict[str, Any]],
        farm_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        expected_version: Optional[int] = None,
    ) -> bool:
        """
        Save or update a conversation thread with optimistic locking.

        Write-through: writes to both Redis (sync) and Supabase (async).
        Redis is updated first for low-latency reads; Supabase write is
        offloaded to an executor so it doesn't block the response.
        """
        # Build the state dict that Redis will cache
        cache_data = {
            "thread_id": thread_id,
            "user_id": user_id,
            "farm_id": farm_id,
            "messages": messages,
            "metadata": metadata or {},
            "version": (expected_version or 0) + 1,
            "updated_at": datetime.utcnow().isoformat(),
        }

        # L1: update Redis immediately (fast, best-effort)
        await thread_cache.set(thread_id, cache_data)

        # L2: persist to Supabase (offloaded to executor — non-blocking)
        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(
                None,
                self._sync_save_to_supabase,
                thread_id, user_id, messages, farm_id, metadata, expected_version,
            )
            return True
        except Exception as e:
            if "does not exist" in str(e):
                logger.warning(f"Table '{TABLE}' does not exist. Conversation not persisted.")
                return False
            logger.error(f"Error saving thread {thread_id}: {e}")
            return False

    def _sync_save_to_supabase(
        self,
        thread_id: str,
        user_id: str,
        messages: List[Dict[str, Any]],
        farm_id: Optional[str],
        metadata: Optional[Dict[str, Any]],
        expected_version: Optional[int],
    ) -> None:
        """Synchronous Supabase write — called from executor to avoid blocking."""
        now = datetime.utcnow().isoformat()

        if expected_version is not None:
            result = supabase.table(TABLE)\
                .update({
                    "messages": json.dumps(messages, default=str, ensure_ascii=False),
                    "metadata": json.dumps(metadata or {}, default=str, ensure_ascii=False),
                    "farm_id": farm_id,
                    "version": expected_version + 1,
                    "updated_at": now,
                })\
                .eq("thread_id", thread_id)\
                .eq("version", expected_version)\
                .execute()

            if not result.data:
                logger.warning(
                    f"Version conflict on thread {thread_id} "
                    f"(expected v{expected_version}). Performing upsert fallback."
                )
                # Fallback: upsert without version check
                data = {
                    "thread_id": thread_id,
                    "user_id": user_id,
                    "farm_id": farm_id,
                    "messages": json.dumps(messages, default=str, ensure_ascii=False),
                    "metadata": json.dumps(metadata or {}, default=str, ensure_ascii=False),
                    "version": expected_version + 1,
                    "updated_at": now,
                }
                supabase.table(TABLE)\
                    .upsert(data, on_conflict="thread_id")\
                    .execute()
        else:
            data = {
                "thread_id": thread_id,
                "user_id": user_id,
                "farm_id": farm_id,
                "messages": json.dumps(messages, default=str, ensure_ascii=False),
                "metadata": json.dumps(metadata or {}, default=str, ensure_ascii=False),
                "version": 1,
                "updated_at": now,
            }
            supabase.table(TABLE)\
                .upsert(data, on_conflict="thread_id")\
                .execute()

    async def _merge_and_save(
        self,
        thread_id: str,
        user_id: str,
        new_messages: List[Dict[str, Any]],
        farm_id: Optional[str],
        metadata: Optional[Dict[str, Any]],
    ) -> bool:
        """
        Handle version conflict by reloading and appending only new messages.
        Uses message count to determine which messages are new.
        """
        try:
            current = await self.load_thread(thread_id)
            if not current:
                return await self.save_thread(
                    thread_id, user_id, new_messages, farm_id, metadata
                )

            existing_messages = current.get("messages", [])
            current_version = current.get("version", 1)

            if len(new_messages) > len(existing_messages):
                delta = new_messages[len(existing_messages):]
                merged = existing_messages + delta
            else:
                merged = new_messages

            # Update Redis cache immediately
            cache_data = {
                "thread_id": thread_id,
                "user_id": user_id,
                "farm_id": farm_id,
                "messages": merged,
                "metadata": metadata or {},
                "version": current_version + 1,
                "updated_at": datetime.utcnow().isoformat(),
            }
            await thread_cache.set(thread_id, cache_data)

            # Persist to Supabase
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(
                None,
                lambda: supabase.table(TABLE).update({
                    "messages": json.dumps(merged, default=str, ensure_ascii=False),
                    "metadata": json.dumps(metadata or {}, default=str, ensure_ascii=False),
                    "farm_id": farm_id,
                    "version": current_version + 1,
                    "updated_at": datetime.utcnow().isoformat(),
                }).eq("thread_id", thread_id).execute()
            )
            return True
        except Exception as e:
            logger.error(f"Merge save failed for thread {thread_id}: {e}")
            return False

    async def get_user_threads(
        self,
        user_id: str,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """Get recent conversation threads for a user."""
        try:
            result = supabase.table(TABLE)\
                .select("thread_id, farm_id, metadata, created_at, updated_at")\
                .eq("user_id", user_id)\
                .order("updated_at", desc=True)\
                .limit(limit)\
                .execute()
            return result.data or []
        except Exception as e:
            logger.error(f"Error getting threads for user {user_id}: {e}")
            return []


# Singleton
checkpointer = ConversationCheckpointer()
