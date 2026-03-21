"""
L3 Diagnosis Persistence Layer
==============================

Provides cached storage for farm satellite diagnosis results using a two-tier
lookup strategy:

    1. **Redis hot cache** — sub-millisecond reads, TTL-based expiry (default 24 h).
    2. **Qdrant payload store** — durable storage with longer TTL (default 168 h).
       Uses dummy zero-vectors since we only need payload filtering, not ANN search.

Lookup flow:
    Redis hit  ->  return immediately
    Redis miss ->  query Qdrant (filter by farm_id + satellite_date)
                   if found and not expired -> repopulate Redis, return
                   else -> return None (cache miss)

All external calls (Redis / Qdrant) are wrapped in try/except so that storage
failures never crash a request.  When no Qdrant URL is configured the store
degrades gracefully to Redis-only (and ultimately to a no-op).
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)

from app.AI_AGENTS_V2.config import agent_config
from app.redis.agent_redis_client import agent_redis_client as redis_client

logger = logging.getLogger(__name__)


class DiagnosisStore:
    """Two-tier (Redis + Qdrant) persistence for farm diagnosis results."""

    def __init__(self) -> None:
        self._client: Optional[AsyncQdrantClient] = None
        self._collection: str = agent_config.qdrant_diagnosis_collection

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def ensure_collection(self) -> None:
        """Initialise the Qdrant client and create the collection if needed."""
        if agent_config.qdrant_url is None:
            logger.warning(
                "qdrant_url is not configured — DiagnosisStore will operate "
                "in degraded mode (Redis-only / no-op)."
            )
            self._client = None
            return

        try:
            self._client = AsyncQdrantClient(
                url=agent_config.qdrant_url,
                api_key=agent_config.qdrant_api_key,
            )
            collections = await self._client.get_collections()
            existing_names = [c.name for c in collections.collections]

            if self._collection not in existing_names:
                await self._client.create_collection(
                    collection_name=self._collection,
                    vectors_config=VectorParams(
                        size=agent_config.diagnosis_vector_dims,
                        distance=Distance.DOT,
                    ),
                    on_disk_payload=True,
                )
                logger.info("Created Qdrant collection '%s'.", self._collection)

            # Ensure payload indexes exist (required by Qdrant 1.17+ for filtering)
            for field_name in ("farm_id", "satellite_date"):
                try:
                    await self._client.create_payload_index(
                        collection_name=self._collection,
                        field_name=field_name,
                        field_schema=PayloadSchemaType.KEYWORD,
                    )
                except Exception:
                    pass  # Index already exists
        except Exception:
            logger.warning(
                "Failed to initialise Qdrant collection '%s'. "
                "DiagnosisStore will operate in degraded mode.",
                self._collection,
                exc_info=True,
            )
            self._client = None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _point_id(farm_id: str, satellite_date: str) -> str:
        """Deterministic UUID-5 for a (farm_id, satellite_date) pair."""
        return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{farm_id}:{satellite_date}"))

    @staticmethod
    def _redis_key(farm_id: str, satellite_date: str) -> str:
        return f"diagnosis:{farm_id}:{satellite_date}"

    @staticmethod
    def _is_expired(payload: Dict[str, Any]) -> bool:
        expires_at = payload.get("expires_at")
        if expires_at is None:
            return False
        try:
            exp = datetime.fromisoformat(expires_at)
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            return datetime.now(timezone.utc) > exp
        except (ValueError, TypeError):
            return False

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    async def get_diagnosis(
        self, farm_id: str, satellite_date: str
    ) -> Optional[Dict[str, Any]]:
        """Return a cached diagnosis or *None* on miss / error.

        Lookup order: Redis -> Qdrant -> None.
        """
        key = self._redis_key(farm_id, satellite_date)

        # Step 1 — Redis hot cache
        try:
            cached = await redis_client.get(key)
            if cached is not None:
                return json.loads(cached)
        except Exception:
            logger.warning("Redis read failed for key '%s'.", key, exc_info=True)

        # Step 2 — Qdrant
        if self._client is None:
            return None

        try:
            results, _ = await self._client.scroll(
                collection_name=self._collection,
                scroll_filter=Filter(
                    must=[
                        FieldCondition(
                            key="farm_id", match=MatchValue(value=farm_id)
                        ),
                        FieldCondition(
                            key="satellite_date",
                            match=MatchValue(value=satellite_date),
                        ),
                    ]
                ),
                limit=1,
                with_payload=True,
            )

            if not results:
                return None

            payload: Dict[str, Any] = results[0].payload  # type: ignore[assignment]

            # Step 3 — expiry check
            if self._is_expired(payload):
                return None

            # Step 4 — repopulate Redis
            try:
                await redis_client.set(
                    key,
                    json.dumps(payload, default=str),
                    ex=agent_config.redis_diagnosis_ttl,
                )
            except Exception:
                logger.warning(
                    "Failed to repopulate Redis for key '%s'.", key, exc_info=True
                )

            return payload
        except Exception:
            logger.warning(
                "Qdrant read failed for farm_id=%s, satellite_date=%s.",
                farm_id,
                satellite_date,
                exc_info=True,
            )
            return None

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    async def save_diagnosis(
        self,
        farm_id: str,
        satellite_date: str,
        diagnosis: Dict[str, Any],
        ttl_hours: int = 168,
    ) -> None:
        """Persist a diagnosis to Qdrant and Redis.  Failures are swallowed."""
        now = datetime.now(timezone.utc)
        point_id = self._point_id(farm_id, satellite_date)

        # Extract convenience fields from the diagnosis dict
        overall_severity: Optional[str] = diagnosis.get("overall_severity")
        conditions: List[str] = []
        for entry in diagnosis.get("stress_conditions", []):
            name = entry.get("name") if isinstance(entry, dict) else None
            if name:
                conditions.append(name)

        payload: Dict[str, Any] = {
            "farm_id": farm_id,
            "satellite_date": satellite_date,
            "result": diagnosis,
            "overall_severity": overall_severity,
            "conditions": conditions,
            "created_at": now.isoformat(),
            "expires_at": (now + timedelta(hours=ttl_hours)).isoformat(),
        }

        # Qdrant upsert
        if self._client is not None:
            try:
                await self._client.upsert(
                    collection_name=self._collection,
                    points=[
                        PointStruct(
                            id=point_id,
                            vector=[0.0] * agent_config.diagnosis_vector_dims,
                            payload=payload,
                        )
                    ],
                )
            except Exception:
                logger.warning(
                    "Qdrant upsert failed for %s:%s.",
                    farm_id,
                    satellite_date,
                    exc_info=True,
                )

        # Redis write
        key = self._redis_key(farm_id, satellite_date)
        try:
            await redis_client.set(
                key,
                json.dumps(payload, default=str),
                ex=agent_config.redis_diagnosis_ttl,
            )
        except Exception:
            logger.warning(
                "Redis write failed for key '%s'.", key, exc_info=True
            )

    # ------------------------------------------------------------------
    # Invalidate
    # ------------------------------------------------------------------

    async def invalidate(self, farm_id: str, satellite_date: str) -> None:
        """Remove a diagnosis from both Redis and Qdrant.  Failures swallowed."""
        key = self._redis_key(farm_id, satellite_date)

        try:
            await redis_client.delete(key)
        except Exception:
            logger.warning(
                "Redis delete failed for key '%s'.", key, exc_info=True
            )

        if self._client is not None:
            try:
                point_id = self._point_id(farm_id, satellite_date)
                await self._client.delete(
                    collection_name=self._collection,
                    points_selector=[point_id],
                )
            except Exception:
                logger.warning(
                    "Qdrant delete failed for %s:%s.",
                    farm_id,
                    satellite_date,
                    exc_info=True,
                )

    # ------------------------------------------------------------------
    # Latest diagnosis for a farm
    # ------------------------------------------------------------------

    async def get_latest_diagnosis(
        self, farm_id: str
    ) -> Optional[Dict[str, Any]]:
        """Return the most recent non-expired diagnosis for *farm_id*, or None."""
        if self._client is None:
            return None

        try:
            results, _ = await self._client.scroll(
                collection_name=self._collection,
                scroll_filter=Filter(
                    must=[
                        FieldCondition(
                            key="farm_id", match=MatchValue(value=farm_id)
                        ),
                    ]
                ),
                limit=10,
                with_payload=True,
            )

            if not results:
                return None

            # Sort client-side by satellite_date descending
            results.sort(
                key=lambda p: p.payload.get("satellite_date", ""),  # type: ignore[union-attr]
                reverse=True,
            )

            for point in results:
                payload: Dict[str, Any] = point.payload  # type: ignore[assignment]
                if not self._is_expired(payload):
                    return payload

            return None
        except Exception:
            logger.warning(
                "Qdrant query failed for latest diagnosis (farm_id=%s).",
                farm_id,
                exc_info=True,
            )
            return None


# Module-level singleton
diagnosis_store = DiagnosisStore()
