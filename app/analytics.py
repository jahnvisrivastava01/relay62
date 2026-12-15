import hashlib
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlparse
from user_agents import parse as parse_ua
from sqlalchemy import update

from app.config import GEOIP_DB_PATH, VISITOR_HASH_SALT
from app.database import AsyncSessionLocal
from app.models import ClickEvent, URLItem

BOT_SIGNATURE_RE = re.compile(
    r"(bot|crawler|spider|slurp|curl|wget|python-requests|httpx|aiohttp|postman|insomnia|"
    r"whatsapp|facebookexternalhit|twitterbot|linkedinbot|slackbot|discordbot|telegrambot|preview|headless)",
    re.IGNORECASE,
)


class OfflineGeoResolver:
    def __init__(self, db_path: str = GEOIP_DB_PATH):
        self._reader = None
        self.enabled = False
        if db_path and os.path.exists(db_path):
            try:
                import geoip2.database
                self._reader = geoip2.database.Reader(db_path)
                self.enabled = True
            except Exception:
                self._reader = None

    def resolve_country(self, ip_address: str, edge_country_header: str = "") -> str:
        if self._reader is not None and ip_address:
            try:
                resp = self._reader.country(ip_address)
                if resp and resp.country and resp.country.name:
                    return resp.country.name
            except Exception:
                pass

        cleaned = (edge_country_header or "").strip()
        if cleaned:
            return cleaned[:64]

        if ip_address in ("127.0.0.1", "::1", "localhost") or ip_address.startswith(("10.", "192.168.", "172.")):
            return "Local Network"
        return "Unknown"


geo_resolver = OfflineGeoResolver()


def compute_daily_visitor_hash(ip_address: str, user_agent_str: str, utc_dt: datetime) -> str:
    day_bucket = utc_dt.strftime("%Y-%m-%d")
    raw = f"{day_bucket}|{ip_address}|{user_agent_str}|{VISITOR_HASH_SALT}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def extract_referrer_domain(referer_header: str) -> str:
    raw = (referer_header or "").strip()
    if not raw:
        return "Direct"
    try:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        return host[:255] if host else "Direct"
    except Exception:
        return "Direct"


def detect_bot(user_agent_str: str, parsed_ua) -> bool:
    if parsed_ua.is_bot:
        return True
    if not user_agent_str or not user_agent_str.strip():
        return True
    return bool(BOT_SIGNATURE_RE.search(user_agent_str))


def extract_client_metadata(
    ip_address: str,
    user_agent_str: str,
    referer_header: str,
    edge_country_header: str,
    clicked_at: datetime,
) -> dict:
    ua = parse_ua(user_agent_str or "")
    is_bot = detect_bot(user_agent_str or "", ua)

    if is_bot:
        device = "Bot / Crawler"
    elif ua.is_mobile:
        device = "Mobile"
    elif ua.is_tablet:
        device = "Tablet"
    else:
        device = "Desktop"

    browser = ua.browser.family or "Unknown"
    os_name = ua.os.family or "Unknown"
    ref_domain = extract_referrer_domain(referer_header)
    country = geo_resolver.resolve_country(ip_address, edge_country_header)
    visitor_hash = compute_daily_visitor_hash(ip_address, user_agent_str or "", clicked_at)

    return {
        "visitor_hash": visitor_hash,
        "device_type": device,
        "os_name": os_name,
        "browser": browser,
        "referrer_domain": ref_domain,
        "country": country,
        "is_bot": is_bot,
    }


async def log_click_background(
    url_id: int,
    short_code: str,
    ip_address: str,
    user_agent_str: str,
    referer_header: str,
    edge_country_header: str,
    clicked_at: datetime,
):
    meta = extract_client_metadata(
        ip_address=ip_address,
        user_agent_str=user_agent_str,
        referer_header=referer_header,
        edge_country_header=edge_country_header,
        clicked_at=clicked_at,
    )

    async with AsyncSessionLocal() as session:
        event = ClickEvent(
            url_id=url_id,
            short_code=short_code,
            clicked_at=clicked_at,
            visitor_hash=meta["visitor_hash"],
            device_type=meta["device_type"],
            os_name=meta["os_name"],
            browser=meta["browser"],
            referrer_domain=meta["referrer_domain"],
            country=meta["country"],
            is_bot=meta["is_bot"],
        )
        session.add(event)

        if meta["is_bot"]:
            await session.execute(
                update(URLItem)
                .where(URLItem.id == url_id)
                .values(
                    click_count=URLItem.click_count + 1,
                    bot_click_count=URLItem.bot_click_count + 1,
                )
            )
        else:
            await session.execute(
                update(URLItem)
                .where(URLItem.id == url_id)
                .values(click_count=URLItem.click_count + 1)
            )
        await session.commit()
