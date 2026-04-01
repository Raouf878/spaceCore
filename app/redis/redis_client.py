import redis.asyncio as redis
from app.config.config import settings

redis_client: redis.Redis = redis.from_url(
    settings.redis_url,
    decode_responses=True,
    health_check_interval=30,   # ping every 30s to keep Railway from closing idle connections
    socket_keepalive=True,
    retry_on_timeout=True,
)

FARM_QUEUE = "farm_queue"
RESULT_QUEUE = "farm:processing:results"
