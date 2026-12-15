import json
import time
import threading
from collections import deque
from typing import Optional, Tuple
from cachetools import TTLCache
from app.config import REDIS_URL, RATE_LIMIT_MAX, RATE_LIMIT_WINDOW_SEC, CACHE_TTL_SEC

LUA_SLIDING_WINDOW_SCRIPT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local current = redis.call('ZCARD', key)

if current >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_after = 1
    if oldest[2] then
        retry_after = math.max(1, math.ceil(tonumber(oldest[2]) + window - now))
    end
    return {0, 0, retry_after}
end

redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, math.ceil(window * 1000))
return {1, limit - current - 1, 0}
"""


class HybridCacheStore:
    def __init__(self, maxsize: int = 10000, ttl: int = CACHE_TTL_SEC):
        self.ttl = ttl
        self._local = TTLCache(maxsize=maxsize, ttl=ttl)
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self._redirect_latencies_ms: deque[float] = deque(maxlen=1000)
        self._redis = None
        self.backend_name = "in-memory-ttl"

        if REDIS_URL:
            try:
                import redis.asyncio as aioredis
                self._redis = aioredis.from_url(REDIS_URL, decode_responses=True)
                self.backend_name = "redis-distributed"
            except Exception:
                self._redis = None

    def record_redirect_latency(self, duration_ms: float):
        with self._lock:
            self._redirect_latencies_ms.append(duration_ms)

    async def get(self, short_code: str) -> Optional[Tuple[str, int, Optional[float]]]:
        if self._redis is not None:
            try:
                raw = await self._redis.get(f"relay62:url:{short_code}")
                if raw is not None:
                    self.hits += 1
                    data = json.loads(raw)
                    return data["long_url"], data["url_id"], data["expires_ts"]
                self.misses += 1
                return None
            except Exception:
                pass

        with self._lock:
            val = self._local.get(short_code)
            if val is not None:
                self.hits += 1
                return val
            self.misses += 1
            return None

    async def set(self, short_code: str, long_url: str, url_id: int, expires_ts: Optional[float]):
        if self._redis is not None:
            try:
                payload = json.dumps({"long_url": long_url, "url_id": url_id, "expires_ts": expires_ts})
                await self._redis.set(f"relay62:url:{short_code}", payload, ex=self.ttl)
            except Exception:
                pass

        with self._lock:
            self._local[short_code] = (long_url, url_id, expires_ts)

    async def invalidate(self, short_code: str):
        if self._redis is not None:
            try:
                await self._redis.delete(f"relay62:url:{short_code}")
            except Exception:
                pass

        with self._lock:
            self._local.pop(short_code, None)

    def reset_metrics(self):
        with self._lock:
            self._local.clear()
            self.hits = 0
            self.misses = 0
            self._redirect_latencies_ms.clear()

    def stats(self) -> dict:
        with self._lock:
            total = self.hits + self.misses
            hit_rate = round((self.hits / total) * 100, 1) if total > 0 else 0.0
            avg_ms = (
                round(sum(self._redirect_latencies_ms) / len(self._redirect_latencies_ms), 2)
                if self._redirect_latencies_ms
                else 0.0
            )
            return {
                "backend": self.backend_name,
                "entries": len(self._local),
                "hits": self.hits,
                "misses": self.misses,
                "hit_rate_pct": hit_rate,
                "avg_redirect_ms": avg_ms,
            }


class HybridSlidingWindowRateLimiter:
    def __init__(self, max_requests: int = RATE_LIMIT_MAX, window_seconds: int = RATE_LIMIT_WINDOW_SEC):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._logs: dict[str, deque] = {}
        self._lock = threading.Lock()
        self._redis = None
        self.backend_name = "in-memory-sliding-window"

        if REDIS_URL:
            try:
                import redis.asyncio as aioredis
                self._redis = aioredis.from_url(REDIS_URL, decode_responses=True)
                self.backend_name = "redis-lua-sliding-window"
            except Exception:
                self._redis = None

    async def is_allowed(self, client_ip: str) -> Tuple[bool, int, int]:
        if self._redis is not None:
            try:
                now = time.time()
                member = f"{now}:{time.monotonic_ns()}"
                res = await self._redis.eval(
                    LUA_SLIDING_WINDOW_SCRIPT,
                    1,
                    f"relay62:rl:{client_ip}",
                    now,
                    self.window_seconds,
                    self.max_requests,
                    member,
                )
                allowed = bool(int(res[0]))
                remaining = int(res[1])
                retry_after = int(res[2])
                return allowed, remaining, retry_after
            except Exception:
                pass

        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            timestamps = self._logs.setdefault(client_ip, deque())
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= self.max_requests:
                retry_after = max(1, int(timestamps[0] + self.window_seconds - now))
                return False, 0, retry_after

            timestamps.append(now)
            remaining = self.max_requests - len(timestamps)
            return True, remaining, 0

    def reset(self):
        with self._lock:
            self._logs.clear()


url_cache = HybridCacheStore(maxsize=10000, ttl=CACHE_TTL_SEC)
rate_limiter = HybridSlidingWindowRateLimiter(max_requests=RATE_LIMIT_MAX, window_seconds=RATE_LIMIT_WINDOW_SEC)
