"""
V2 Agent Configuration
======================
Extends the main app config with V2-specific settings.
"""

from typing import Optional
import logging
from app.config.config import get_settings

logger = logging.getLogger(__name__)

_settings = get_settings()


class AgentConfig:
    """Centralized configuration for V2 agents."""

    # ── LLM ──────────────────────────────────────────────────────────────
    anthropic_api_key: str = _settings.anthropic_api_key or ""

    # Routing (intent classification) — fast & cheap
    use_ollama_for_routing: bool = _settings.use_ollama_for_routing
    ollama_base_url: str = _settings.ollama_base_url
    ollama_routing_model: str = _settings.ollama_routing_model
    routing_temperature: float = 0.3
    routing_max_tokens: int = 256

    # Analysis (main reasoning) — powerful
    analysis_model: str = "claude-sonnet-4-20250514"
    analysis_temperature: float = 0.7
    analysis_max_tokens: int = 4096

    # Fallback routing model (when Ollama is disabled)
    routing_fallback_model: str = "claude-haiku-4-5-20251001"

    # ── Neo4j ────────────────────────────────────────────────────────────
    neo4j_uri: str = _settings.neo4j_uri
    neo4j_user: str = _settings.neo4j_user
    neo4j_password: str = _settings.neo4j_password

    # ── Qdrant (diagnosis persistence) ────────────────────────────────────
    qdrant_url: Optional[str] = _settings.qdrant_url
    qdrant_api_key: Optional[str] = _settings.qdrant_api_key
    qdrant_diagnosis_collection: str = "farm_diagnoses"
    diagnosis_vector_dims: int = 1024

    # ── Redis TTLs ─────────────────────────────────────────────────────
    redis_thread_ttl: int = 7200            # 2 hours — L1 in-thread cache
    redis_diagnosis_ttl: int = 86400        # 24 hours — L3 diagnosis hot cache

    # ── Weather (OpenMeteo — free, no key) ───────────────────────────────
    openmeteo_base_url: str = "https://api.open-meteo.com/v1/forecast"

    # ── Agent behavior ───────────────────────────────────────────────────
    max_agent_iterations: int = 15       # ReAct loop cap
    max_subagent_depth: int = 3          # prevent infinite spawning
    max_retries: int = 3                 # tool call retries
    default_planning_days: int = 7

    # ── Skills ───────────────────────────────────────────────────────────
    allow_user_skills: bool = True       # enable user-defined skill injection
    max_skill_length: int = 5000         # cap injected skill length

    def validate(self):
        """Validate critical config at startup. Call from app lifespan."""
        errors = []
        if not self.anthropic_api_key:
            errors.append("ANTHROPIC_API_KEY is not set")
        if not self.neo4j_uri:
            errors.append("NEO4J_URI is not set")
        if self.use_ollama_for_routing and not self.ollama_base_url:
            errors.append("OLLAMA_BASE_URL is not set but use_ollama_for_routing=True")
        if errors:
            for e in errors:
                logger.error(f"[V2 Config] {e}")
            raise ValueError(f"V2 Agent config validation failed: {'; '.join(errors)}")
        logger.info("[V2 Config] Validated OK")


agent_config = AgentConfig()
