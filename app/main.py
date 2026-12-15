import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import FastAPI, Depends, HTTPException, Request, BackgroundTasks, Query, status
from fastapi.responses import RedirectResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import select, desc, func, distinct
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import DATABASE_URL
from app.database import init_db, get_db
from app.models import URLItem, ClickEvent
from app.base62 import encode_id, validate_custom_alias
from app.security import normalize_and_validate_url
from app.cache import url_cache, rate_limiter
from app.analytics import log_click_background, geo_resolver


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title="Relay62 — High-Throughput URL Shortener & Click Analytics",
    description="Base62 + Custom Alias URL shortener with 302 tracking, PostgreSQL/SQLite persistence, Hybrid Redis/Memory Cache-Aside, Atomic Sliding Window Rate Limiter, and Privacy-Safe Async Click Analytics.",
    version="3.1.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


class ShortenRequest(BaseModel):
    long_url: str = Field(..., min_length=4, max_length=2048)
    custom_alias: Optional[str] = Field(default=None, max_length=24)
    expires_in_minutes: Optional[int] = Field(default=None, ge=1, le=525600)
    deduplicate: bool = Field(default=True)


class UpdateLinkRequest(BaseModel):
    long_url: Optional[str] = Field(default=None, min_length=4, max_length=2048)
    custom_alias: Optional[str] = Field(default=None, max_length=24)
    expires_in_minutes: Optional[int] = Field(default=None, ge=0, le=525600)


class ShortenResponse(BaseModel):
    short_code: str
    short_url: str
    long_url: str
    normalized_url: str
    is_custom_alias: bool
    deduplicated: bool
    expires_at: Optional[str]
    rate_limit_remaining: int


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "127.0.0.1"


def _to_utc_dt(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _to_utc_ts(dt: Optional[datetime]) -> Optional[float]:
    if dt is None:
        return None
    return _to_utc_dt(dt).timestamp()


def _to_utc_iso(dt: Optional[datetime]) -> Optional[str]:
    """Always emit explicit UTC ISO-8601 with trailing 'Z' so browsers convert to local timezone (e.g. IST)."""
    if dt is None:
        return None
    return _to_utc_dt(dt).isoformat().replace("+00:00", "Z")


@app.get("/health")
async def health_check():
    db_type = "postgresql" if "postgresql" in DATABASE_URL else "sqlite"
    return {
        "status": "ok",
        "database_backend": db_type,
        "cache_backend": url_cache.backend_name,
        "rate_limiter_backend": rate_limiter.backend_name,
        "geoip_mmdb_loaded": geo_resolver.enabled,
    }


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/api/shorten", response_model=ShortenResponse, status_code=status.HTTP_201_CREATED)
async def create_short_url(
    payload: ShortenRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    client_ip = get_client_ip(request)
    allowed, remaining, retry_after = await rate_limiter.is_allowed(client_ip)
    if not allowed:
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={
                "detail": f"Rate limit exceeded. Try again in {retry_after}s.",
                "retry_after": retry_after,
            },
            headers={"Retry-After": str(retry_after)},
        )

    try:
        normalized = normalize_and_validate_url(payload.long_url)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    now_utc = datetime.now(timezone.utc)
    base_url = str(request.base_url).rstrip("/")

    if payload.deduplicate and not payload.custom_alias:
        existing_res = await db.execute(
            select(URLItem)
            .where(URLItem.normalized_url == normalized, URLItem.is_custom_alias == False)
            .order_by(desc(URLItem.id))
        )
        existing_item = existing_res.scalars().first()
        if existing_item:
            exp_ts = _to_utc_ts(existing_item.expires_at)
            if exp_ts is None or now_utc.timestamp() < exp_ts:
                await url_cache.set(existing_item.short_code, existing_item.long_url, existing_item.id, exp_ts)
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content=ShortenResponse(
                        short_code=existing_item.short_code,
                        short_url=f"{base_url}/{existing_item.short_code}",
                        long_url=existing_item.long_url,
                        normalized_url=existing_item.normalized_url,
                        is_custom_alias=existing_item.is_custom_alias,
                        deduplicated=True,
                        expires_at=_to_utc_iso(existing_item.expires_at),
                        rate_limit_remaining=remaining,
                    ).model_dump(),
                )

    custom_slug = None
    if payload.custom_alias and payload.custom_alias.strip():
        try:
            custom_slug = validate_custom_alias(payload.custom_alias)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

        collision_res = await db.execute(select(URLItem).where(URLItem.short_code == custom_slug))
        if collision_res.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Alias '/{custom_slug}' is already taken.",
            )

    expires_at = None
    if payload.expires_in_minutes:
        expires_at = now_utc + timedelta(minutes=payload.expires_in_minutes)

    new_item = URLItem(
        long_url=normalized,
        normalized_url=normalized,
        is_custom_alias=bool(custom_slug),
        expires_at=expires_at,
    )
    db.add(new_item)
    await db.flush()

    short_code = custom_slug if custom_slug else encode_id(new_item.id)
    if not custom_slug:
        while True:
            clash = await db.execute(select(URLItem).where(URLItem.short_code == short_code))
            if clash.scalar_one_or_none() is None:
                break
            new_item.id += 1
            short_code = encode_id(new_item.id)

    new_item.short_code = short_code
    await db.commit()
    await db.refresh(new_item)

    expires_ts = _to_utc_ts(expires_at)
    await url_cache.set(short_code, new_item.long_url, new_item.id, expires_ts)

    return ShortenResponse(
        short_code=short_code,
        short_url=f"{base_url}/{short_code}",
        long_url=new_item.long_url,
        normalized_url=new_item.normalized_url,
        is_custom_alias=new_item.is_custom_alias,
        deduplicated=False,
        expires_at=_to_utc_iso(expires_at),
        rate_limit_remaining=remaining,
    )


@app.patch("/api/links/{short_code}")
async def update_link(
    short_code: str,
    payload: UpdateLinkRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(URLItem).where(URLItem.short_code == short_code))
    url_item = result.scalar_one_or_none()
    if not url_item:
        raise HTTPException(status_code=404, detail="Short link not found.")

    old_code = url_item.short_code

    if payload.long_url is not None:
        try:
            normalized = normalize_and_validate_url(payload.long_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        url_item.long_url = normalized
        url_item.normalized_url = normalized

    if payload.custom_alias is not None and payload.custom_alias.strip() != old_code:
        try:
            new_slug = validate_custom_alias(payload.custom_alias)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        clash = await db.execute(select(URLItem).where(URLItem.short_code == new_slug))
        if clash.scalar_one_or_none():
            raise HTTPException(status_code=409, detail=f"Alias '/{new_slug}' is already taken.")
        url_item.short_code = new_slug
        url_item.is_custom_alias = True

    if payload.expires_in_minutes is not None:
        if payload.expires_in_minutes == 0:
            url_item.expires_at = None
        else:
            url_item.expires_at = datetime.now(timezone.utc) + timedelta(minutes=payload.expires_in_minutes)

    await db.commit()
    await db.refresh(url_item)

    await url_cache.invalidate(old_code)
    await url_cache.set(url_item.short_code, url_item.long_url, url_item.id, _to_utc_ts(url_item.expires_at))

    base_url = str(request.base_url).rstrip("/")
    return {
        "short_code": url_item.short_code,
        "short_url": f"{base_url}/{url_item.short_code}",
        "long_url": url_item.long_url,
        "expires_at": _to_utc_iso(url_item.expires_at),
    }


@app.get("/api/links")
async def list_links(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(URLItem).order_by(desc(URLItem.created_at)).limit(30))
    items = result.scalars().all()
    now_ts = datetime.now(timezone.utc).timestamp()

    data = []
    for item in items:
        exp_ts = _to_utc_ts(item.expires_at)
        is_expired = bool(exp_ts is not None and now_ts > exp_ts)
        human_clicks = max(0, (item.click_count or 0) - (item.bot_click_count or 0))
        data.append({
            "id": item.id,
            "short_code": item.short_code,
            "long_url": item.long_url,
            "is_custom_alias": item.is_custom_alias,
            "click_count": item.click_count,
            "human_clicks": human_clicks,
            "bot_clicks": item.bot_click_count or 0,
            "created_at": _to_utc_iso(item.created_at),
            "expires_at": _to_utc_iso(item.expires_at),
            "is_expired": is_expired,
        })

    return {
        "links": data,
        "cache_stats": url_cache.stats(),
        "infra": {
            "database": "PostgreSQL" if "postgresql" in DATABASE_URL else "SQLite",
            "cache": url_cache.backend_name,
            "rate_limiter": rate_limiter.backend_name,
            "geoip_offline": geo_resolver.enabled,
            "max_requests": rate_limiter.max_requests,
            "window_seconds": rate_limiter.window_seconds,
        },
    }


def _build_time_series(clicks: list[ClickEvent], range_key: str, now_utc: datetime) -> list[dict]:
    if range_key == "24h":
        current_hour = now_utc.replace(minute=0, second=0, microsecond=0)
        buckets = []
        index_map = {}
        for i in range(23, -1, -1):
            slot = current_hour - timedelta(hours=i)
            key = slot.strftime("%Y-%m-%d %H:00")
            entry = {
                "timestamp": _to_utc_iso(slot),
                "label": slot.strftime("%H:00"),
                "key": key,
                "total": 0,
                "human": 0,
            }
            buckets.append(entry)
            index_map[key] = entry

        for c in clicks:
            dt = _to_utc_dt(c.clicked_at)
            k = dt.strftime("%Y-%m-%d %H:00")
            if k in index_map:
                index_map[k]["total"] += 1
                if not c.is_bot:
                    index_map[k]["human"] += 1
        return buckets

    days = 30 if range_key == "30d" else 7
    today = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    buckets = []
    index_map = {}
    for i in range(days - 1, -1, -1):
        slot = today - timedelta(days=i)
        key = slot.strftime("%Y-%m-%d")
        entry = {
            "timestamp": _to_utc_iso(slot),
            "label": slot.strftime("%b %d"),
            "key": key,
            "total": 0,
            "human": 0,
        }
        buckets.append(entry)
        index_map[key] = entry

    for c in clicks:
        dt = _to_utc_dt(c.clicked_at)
        k = dt.strftime("%Y-%m-%d")
        if k in index_map:
            index_map[k]["total"] += 1
            if not c.is_bot:
                index_map[k]["human"] += 1
    return buckets


@app.get("/api/analytics/{short_code}")
async def get_analytics(
    short_code: str,
    range_window: str = Query(default="24h", pattern="^(24h|7d|30d)$"),
    include_bots: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(URLItem).where(URLItem.short_code == short_code))
    url_item = result.scalar_one_or_none()
    if not url_item:
        raise HTTPException(status_code=404, detail="Short link not found")

    now_utc = datetime.now(timezone.utc)
    if range_window == "24h":
        since_dt = now_utc - timedelta(hours=24)
    elif range_window == "30d":
        since_dt = now_utc - timedelta(days=30)
    else:
        since_dt = now_utc - timedelta(days=7)

    clicks_res = await db.execute(
        select(ClickEvent)
        .where(ClickEvent.short_code == short_code, ClickEvent.clicked_at >= since_dt)
        .order_by(desc(ClickEvent.clicked_at))
        .limit(2000)
    )
    window_clicks = clicks_res.scalars().all()

    unique_all_res = await db.execute(
        select(func.count(distinct(ClickEvent.visitor_hash))).where(
            ClickEvent.short_code == short_code,
            ClickEvent.is_bot == False,
        )
    )
    unique_human_visitors = unique_all_res.scalar() or 0

    filtered_clicks = window_clicks if include_bots else [c for c in window_clicks if not c.is_bot]

    devices, os_map, browsers, referrers, countries = {}, {}, {}, {}, {}
    for c in filtered_clicks:
        devices[c.device_type] = devices.get(c.device_type, 0) + 1
        os_map[c.os_name] = os_map.get(c.os_name, 0) + 1
        browsers[c.browser] = browsers.get(c.browser, 0) + 1
        referrers[c.referrer_domain] = referrers.get(c.referrer_domain, 0) + 1
        countries[c.country] = countries.get(c.country, 0) + 1

    human_total = max(0, (url_item.click_count or 0) - (url_item.bot_click_count or 0))
    time_series = _build_time_series(window_clicks, range_window, now_utc)

    return {
        "short_code": url_item.short_code,
        "long_url": url_item.long_url,
        "metrics": {
            "total_clicks": url_item.click_count or 0,
            "human_clicks": human_total,
            "bot_clicks": url_item.bot_click_count or 0,
            "unique_visitors": unique_human_visitors,
        },
        "system_health": url_cache.stats(),
        "range_window": range_window,
        "include_bots": include_bots,
        "time_series": time_series,
        "breakdown": {
            "devices": devices,
            "os": os_map,
            "browsers": browsers,
            "referrers": referrers,
            "countries": countries,
        },
        "recent_clicks": [
            {
                "clicked_at": _to_utc_iso(c.clicked_at),
                "device": c.device_type,
                "os": c.os_name,
                "browser": c.browser,
                "referrer": c.referrer_domain,
                "country": c.country,
                "is_bot": c.is_bot,
            }
            for c in window_clicks[:15]
        ],
    }


@app.delete("/api/links/{short_code}")
async def delete_link(short_code: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(URLItem).where(URLItem.short_code == short_code))
    url_item = result.scalar_one_or_none()
    if not url_item:
        raise HTTPException(status_code=404, detail="Short link not found")
    await db.delete(url_item)
    await db.commit()
    await url_cache.invalidate(short_code)
    return {"deleted": short_code}


@app.get("/{short_code}")
async def redirect_short_url(
    short_code: str,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    if short_code in ("favicon.ico", "robots.txt"):
        raise HTTPException(status_code=404)

    t0 = time.perf_counter()
    now_dt = datetime.now(timezone.utc)
    now_ts = now_dt.timestamp()

    cached = await url_cache.get(short_code)
    if cached is not None:
        long_url, url_id, expires_ts = cached
        if expires_ts is not None and now_ts > expires_ts:
            await url_cache.invalidate(short_code)
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="This short link has expired.")
    else:
        result = await db.execute(select(URLItem).where(URLItem.short_code == short_code))
        url_item = result.scalar_one_or_none()
        if not url_item:
            raise HTTPException(status_code=404, detail="Short URL not found.")

        expires_ts = _to_utc_ts(url_item.expires_at)
        if expires_ts is not None and now_ts > expires_ts:
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="This short link has expired.")

        long_url = url_item.long_url
        url_id = url_item.id
        await url_cache.set(short_code, long_url, url_id, expires_ts)

    client_ip = get_client_ip(request)
    user_agent = request.headers.get("user-agent", "")
    referer = request.headers.get("referer", "")
    edge_country = request.headers.get("cf-ipcountry") or request.headers.get("x-vercel-ip-country") or ""

    background_tasks.add_task(
        log_click_background,
        url_id=url_id,
        short_code=short_code,
        ip_address=client_ip,
        user_agent_str=user_agent,
        referer_header=referer,
        edge_country_header=edge_country,
        clicked_at=now_dt,
    )

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    url_cache.record_redirect_latency(elapsed_ms)

    return RedirectResponse(
        url=long_url,
        status_code=status.HTTP_302_FOUND,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "X-Redirect-Latency-Ms": f"{elapsed_ms:.2f}",
        },
    )
