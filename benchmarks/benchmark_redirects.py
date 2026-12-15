"""
Async Load Benchmark for Relay62 Redirect Engine:
Compares Cached (Cache-Aside Hit) vs. Uncached (PostgreSQL/SQLite DB Lookup) p50/p95/p99 latency and RPS.

Usage:
    python benchmarks/benchmark_redirects.py
"""

import asyncio
import statistics
import time
from httpx import AsyncClient, ASGITransport

from app.main import app
from app.database import init_db
from app.cache import url_cache


async def measure_batch(client: AsyncClient, code: str, total_requests: int, concurrency: int, uncached: bool) -> list[float]:
    sem = asyncio.Semaphore(concurrency)
    latencies_ms: list[float] = []

    async def single_req():
        async with sem:
            if uncached:
                await url_cache.invalidate(code)
            t0 = time.perf_counter()
            res = await client.get(f"/{code}", follow_redirects=False)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            assert res.status_code == 302
            latencies_ms.append(elapsed_ms)

    await asyncio.gather(*(single_req() for _ in range(total_requests)))
    return latencies_ms


def summarize(label: str, latencies: list[float], wall_sec: float):
    s = sorted(latencies)
    n = len(s)
    p50 = statistics.median(s)
    p95 = s[int(n * 0.95) - 1]
    p99 = s[int(n * 0.99) - 1]
    rps = n / wall_sec
    print(f"{label:<26} | Req: {n:<5} | RPS: {rps:>8.1f}/s | p50: {p50:>6.2f} ms | p95: {p95:>6.2f} ms | p99: {p99:>6.2f} ms")


async def main():
    await init_db()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://benchmark") as client:
        res = await client.post("/api/shorten", json={"long_url": "https://en.wikipedia.org/wiki/Systems_design", "deduplicate": False})
        code = res.json()["short_code"]

        await measure_batch(client, code, total_requests=50, concurrency=10, uncached=False)

        t0 = time.perf_counter()
        cached_lat = await measure_batch(client, code, total_requests=1000, concurrency=25, uncached=False)
        cached_wall = time.perf_counter() - t0

        t1 = time.perf_counter()
        uncached_lat = await measure_batch(client, code, total_requests=500, concurrency=15, uncached=True)
        uncached_wall = time.perf_counter() - t1

        print("\n=== Relay62 Redirect Latency Benchmark (25 Concurrent Workers) ===")
        summarize("Cache-Aside Hit (Memory)", cached_lat, cached_wall)
        summarize("Cache Miss (DB Query)", uncached_lat, uncached_wall)


if __name__ == "__main__":
    asyncio.run(main())
