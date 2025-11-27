import redis.asyncio as redis
from app.config.config import settings

redis_client: redis.Redis = redis.from_url(
    settings.redis_url, decode_responses=True
)

FARM_QUEUE = "farm_queue"
RESULT_QUEUE = "farm:processing:results"
