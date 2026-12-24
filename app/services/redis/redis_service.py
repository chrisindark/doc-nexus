from __future__ import annotations

import logging
from typing import Any

from redis import asyncio as aioredis

from app.core.config import config
from app.core.degradation import mark_cache_degraded
from app.core.logger import log_latency

logger = logging.getLogger(__name__)


class RedisService:
    """
    Generic asynchronous Redis client service.
    Provides key-value caching, TTL management, atomic counters, and pipeline executions.
    """

    def __init__(self, redis_url: str | None = None) -> None:
        self.redis_url = redis_url or config.REDIS_URL
        self.redis = aioredis.from_url(self.redis_url, decode_responses=True)
        self.ttl = int(config.REDIS_TTL)
        logger.info(f"Connecting to Redis at {self.redis_url}")

    async def ping(self) -> bool:
        try:
            return bool(await self.redis.ping())
        except aioredis.ConnectionError as e:
            logger.error(f"Error in Redis connection: {e}")
            return False

    @log_latency()
    async def get(self, key: str) -> str | None:
        """Retrieve a value from Redis cache."""
        try:
            cached_data = await self.redis.get(key)
            if cached_data:
                logger.debug("Redis cache hit for key: %s", key)
                return cached_data
        except Exception as e:
            logger.error(f"Failed to get data from Redis: {e}")
            mark_cache_degraded("redis_read_failed")

        return None

    @log_latency()
    async def set(self, key: str, value: str, ttl: int | None = None) -> Any:
        """Cache value in Redis with TTL."""
        try:
            expire_time = ttl if ttl is not None else self.ttl
            return await self.redis.set(key, value, ex=expire_time)
        except Exception as e:
            logger.error(f"Failed to save data to Redis: {e}")
            return None

    @log_latency()
    async def delete(self, key: str) -> Any:
        """Delete a key from Redis cache."""
        try:
            return await self.redis.delete(key)
        except Exception as e:
            logger.error(f"Failed to delete key from Redis: {e}")
            return None

    async def close(self) -> None:
        """Close Redis connection."""
        await self.redis.close()

    async def expire(self, key: str, seconds: int) -> Any:
        try:
            return await self.redis.expire(key, seconds)
        except Exception as e:
            logger.error(f"Failed to expire key in Redis: {e}")
            return None

    async def incr(self, key: str) -> int | None:
        try:
            return await self.redis.incr(key)
        except Exception as e:
            logger.error(f"Failed to increment key in Redis: {e}")
            return None

    async def remaining_ttl(self, key: str) -> int | None:
        """Remaining TTL in seconds (-2 missing key, -1 no expiry), or None on error."""
        try:
            return await self.redis.ttl(key)
        except Exception as e:
            logger.error(f"Failed to read TTL for {key} from Redis: {e}")
            return None

    async def incr_with_ttl(self, key: str, ttl: int) -> int | None:
        """
        Increment a counter and guarantee the key always has a TTL.
        Uses a pipeline to execute INCR and EXPIRE atomically.
        """
        try:
            async with self.redis.pipeline(transaction=True) as pipe:
                pipe.incr(key)
                pipe.expire(key, ttl, nx=True)
                results = await pipe.execute()
                return int(results[0]) if results else None
        except Exception as e:
            logger.error(f"Failed atomic incr_with_ttl for key {key}: {e}")
            return None

    def pipeline(self, transaction: bool = True):
        return self.redis.pipeline(transaction=transaction)
