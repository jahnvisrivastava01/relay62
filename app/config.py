import os
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse
from dotenv import load_dotenv

load_dotenv()


def get_database_url() -> tuple[str, dict]:
    raw = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./shortener.db").strip()

    if raw.startswith("postgres://"):
        raw = raw.replace("postgres://", "postgresql+asyncpg://", 1)
    elif raw.startswith("postgresql://") and "+asyncpg" not in raw:
        raw = raw.replace("postgresql://", "postgresql+asyncpg://", 1)

    if raw.startswith("sqlite"):
        return raw, {"check_same_thread": False}

    # asyncpg uses 'ssl' rather than libpq's 'sslmode' query parameter
    parsed = urlparse(raw)
    qs = parse_qs(parsed.query)
    connect_args: dict = {}

    if "sslmode" in qs:
        mode = qs.pop("sslmode")[0].lower()
        if mode in ("require", "verify-ca", "verify-full"):
            connect_args["ssl"] = "require"

    # Disable prepared statement cache for Supabase PgBouncer transaction poolers (port 6543)
    if parsed.port == 6543 or "pooler.supabase.com" in (parsed.hostname or ""):
        connect_args["statement_cache_size"] = 0

    clean_query = urlencode(qs, doseq=True)
    clean_url = urlunparse(parsed._replace(query=clean_query))
    return clean_url, connect_args


DATABASE_URL, DB_CONNECT_ARGS = get_database_url()
REDIS_URL: str | None = os.getenv("REDIS_URL", "").strip() or None
GEOIP_DB_PATH: str = os.getenv("GEOIP_DB_PATH", "data/GeoLite2-Country.mmdb").strip()
VISITOR_HASH_SALT: str = os.getenv("VISITOR_HASH_SALT", "relay62-privacy-salt-2026")
BASE62_OFFSET: int = int(os.getenv("BASE62_OFFSET", "0"))
RATE_LIMIT_MAX: int = int(os.getenv("RATE_LIMIT_MAX", "15"))
RATE_LIMIT_WINDOW_SEC: int = int(os.getenv("RATE_LIMIT_WINDOW_SEC", "60"))
CACHE_TTL_SEC: int = int(os.getenv("CACHE_TTL_SEC", "3600"))
