# app/config.py
from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import Optional
from pathlib import Path

# Resolve .env relative to the project root (two levels up from this file)
_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

class Settings(BaseSettings):
    # Supabase
    supabase_url: str
    supabase_key: str  # service_role key for backend
    

    debug: bool = True
    environment: str = "development"
    secret_key: str= "dev-secret-key"

    anthropic_api_key: Optional[str] = None

    neo4j_uri: str
    neo4j_user: str = "neo4j"
    neo4j_password: str

    qdrant_url: Optional[str] = None
    qdrant_api_key: Optional[str] = None
    qdrant_collection: str = "crop-monitoring"

    coyage_api_key: Optional[str] = None

    weather_api_key: Optional[str] = None
    weather_api_url: Optional[str] = None

    database_url: Optional[str] = None
    # Redis — worker queue (local Redis on Railway)
    redis_url: str
    # Redis — AI Agents V2 (Upstash)
    agent_redis_url: str
    
    # Processing
    max_workers: int = 10
    max_cloud_cover: float = 20.0
    backfill_interval_days: int = 5

    ollama_base_url: str = "https://ollama-production-583a.up.railway.app"
    ollama_routing_model: str = "qwen2.5:1.5b"
    use_ollama_for_routing: bool = False

    # Telegram channel connector
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    telegram_bot_username: str = ""
    channel_link_ttl: int = 600       # seconds — one-time link token TTL
    telegram_rate_limit: int = 20     # max messages per user per minute

    class Config:
        env_file = str(_ENV_FILE)
        extra = "ignore"

@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()

settings = get_settings()