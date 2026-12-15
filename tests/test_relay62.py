from datetime import datetime, timedelta, timezone
import pytest

from app.base62 import encode_id, decode_code, validate_custom_alias
from app.security import normalize_and_validate_url
from app.analytics import compute_daily_visitor_hash, extract_referrer_domain
from app.cache import url_cache, rate_limiter
from app.config import get_database_url


def test_base62_roundtrip_and_short_codes():
    assert encode_id(0, offset=0) == "a"
    assert encode_id(1, offset=0) == "b"
    assert encode_id(61, offset=0) == "9"
    assert encode_id(62, offset=0) == "ba"

    for sample_id in [1, 42, 999, 125_432, 9_876_543]:
        code = encode_id(sample_id, offset=0)
        assert decode_code(code, offset=0) == sample_id


def test_postgres_url_normalization(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require")
    url, args = get_database_url()
    assert url.startswith("postgresql+asyncpg://")
    assert "sslmode=" not in url
    assert args.get("ssl") == "require"
    assert args.get("statement_cache_size") == 0


def test_url_safety_and_canonical_normalization():
    for bad in ["javascript:alert(1)", "data:text/html;base64,PHNjcmlwdD4=", "file:///etc/passwd", "http://127.0.0.1:8000"]:
        with pytest.raises(ValueError):
            normalize_and_validate_url(bad)

    u1 = normalize_and_validate_url("HTTPS://Example.COM:443/docs/?b=2&a=1")
    u2 = normalize_and_validate_url("https://example.com/docs?a=1&b=2")
    assert u1 == u2 == "https://example.com/docs?a=1&b=2"


def test_privacy_hash_and_referrer_domain():
    dt = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    next_day = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)

    h1 = compute_daily_visitor_hash("203.0.113.5", "Mozilla/5.0 Chrome/131.0", dt)
    h2 = compute_daily_visitor_hash("203.0.113.5", "Mozilla/5.0 Chrome/131.0", dt)
    h3 = compute_daily_visitor_hash("203.0.113.5", "Mozilla/5.0 Chrome/131.0", next_day)

    assert h1 == h2
    assert h1 != h3
    assert "203.0.113.5" not in h1

    assert extract_referrer_domain("https://www.linkedin.com/feed/update/123") == "linkedin.com"
    assert extract_referrer_domain("") == "Direct"


@pytest.mark.asyncio
async def test_unique_visitors_utc_timestamps_bot_filtering_and_time_series(test_client):
    res = await test_client.post("/api/shorten", json={"long_url": "https://example.com/launch", "custom_alias": "launch"})
    assert res.status_code == 201

    headers_a = {
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1",
        "Referer": "https://www.linkedin.com/posts/demo",
        "X-Forwarded-For": "198.51.100.10",
    }
    await test_client.get("/launch", headers=headers_a, follow_redirects=False)
    await test_client.get("/launch", headers=headers_a, follow_redirects=False)

    headers_b = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
        "Referer": "https://web.whatsapp.com/",
        "X-Forwarded-For": "198.51.100.22",
    }
    await test_client.get("/launch", headers=headers_b, follow_redirects=False)

    headers_bot = {
        "User-Agent": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
        "X-Forwarded-For": "66.249.66.1",
    }
    await test_client.get("/launch", headers=headers_bot, follow_redirects=False)

    stats_res = await test_client.get("/api/analytics/launch?range_window=24h&include_bots=false")
    assert stats_res.status_code == 200
    body = stats_res.json()

    assert body["metrics"]["total_clicks"] == 4
    assert body["metrics"]["human_clicks"] == 3
    assert body["metrics"]["bot_clicks"] == 1
    assert body["metrics"]["unique_visitors"] == 2
    assert body["breakdown"]["referrers"]["linkedin.com"] == 2
    assert body["breakdown"]["referrers"]["web.whatsapp.com"] == 1
    assert len(body["time_series"]) == 24

    # Verify timestamps end with 'Z' so frontend renders exact local timezone (e.g., IST)
    assert body["recent_clicks"][0]["clicked_at"].endswith("Z")
    assert body["time_series"][0]["timestamp"].endswith("Z")


@pytest.mark.asyncio
async def test_expired_link_returns_410_and_rate_limiter_429(test_client):
    res = await test_client.post(
        "/api/shorten",
        json={"long_url": "https://example.com/flash", "custom_alias": "flash", "expires_in_minutes": 1},
    )
    assert res.status_code == 201

    past_ts = (datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()
    await url_cache.set("flash", "https://example.com/flash", 1, past_ts)
    assert (await test_client.get("/flash", follow_redirects=False)).status_code == 410

    rate_limiter.reset()
    orig = rate_limiter.max_requests
    rate_limiter.max_requests = 2
    try:
        assert (await test_client.post("/api/shorten", json={"long_url": "https://example.com/a"})).status_code == 201
        assert (await test_client.post("/api/shorten", json={"long_url": "https://example.com/b"})).status_code == 201
        blocked = await test_client.post("/api/shorten", json={"long_url": "https://example.com/c"})
        assert blocked.status_code == 429
    finally:
        rate_limiter.max_requests = orig
