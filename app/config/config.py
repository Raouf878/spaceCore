# app/config.py
from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import Optional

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

    qdrant_url: Optional[str] = "https://7720fcbe-53c3-465f-bde0-57ec1108da41.europe-west3-0.gcp.cloud.qdrant.io"
    qdrant_api_key: Optional[str] = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJhY2Nlc3MiOiJtIn0.UQ4Y8dqOydlHjEjkXQQshL_qikYWCOF2sxkYugN__Ss"
    qdrant_collection: str = "crop-monitoring"

    coyage_api_key: Optional[str] = "pa-7Whak5qpAu46aBf9jI7z6Glz2O19dA8tDlx46n1GvoF"

    weather_api_key: Optional[str] = None
    weather_api_url: Optional[str] = None

    database_url: Optional[str] = None
    # Redis (Upstash)
    redis_url: str
    
    # Processing
    max_workers: int = 10
    max_cloud_cover: float = 20.0

    ollama_base_url: str = "https://ollama-production-583a.up.railway.app"
    ollama_routing_model: str = "qwen2.5:1.5b"
    use_ollama_for_routing: bool = True
    
    class Config:
        env_file = ".env"
        extra = "ignore"

@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()

settings = get_settings()