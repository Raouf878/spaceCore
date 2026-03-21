import redis.asyncio as redis
from app.config.config import settings

agent_redis_client: redis.Redis = redis.from_url(
    settings.agent_redis_url, decode_responses=True
)
