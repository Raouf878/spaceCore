# app/config.py
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    # Supabase
    supabase_url: str
    supabase_key: str  # service_role key for backend
    
    # Redis (Upstash)
    redis_url: str
    
    # Processing
    max_workers: int = 10
    max_cloud_cover: float = 20.0
    
    class Config:
        env_file = ".env"

settings = Settings()