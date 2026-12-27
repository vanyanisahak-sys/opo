"""Redis fixed-window rate limiter with atomic Lua increment/expiry."""
from __future__ import annotations

from redis import Redis


INCREMENT_SCRIPT = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return current
"""


class RateLimitExceeded(Exception):
    pass


class RedisRateLimiter:
    def __init__(self, client: Redis, limit: int, window_seconds: int = 60):
        self.client = client
        self.limit = limit
        self.window_seconds = window_seconds
        self.script = client.register_script(INCREMENT_SCRIPT)

    def check(self, tenant_id: str, bucket: str = "api") -> None:
        key = f"usiar:rate:{tenant_id}:{bucket}:{int(__import__('time').time()) // self.window_seconds}"
        count = int(self.script(keys=[key], args=[self.window_seconds]))
        if count > self.limit:
            raise RateLimitExceeded("tenant rate limit exceeded")
