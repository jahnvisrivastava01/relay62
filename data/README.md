# Offline GeoIP Database (Optional)

To enable offline country-level geo lookups with zero external HTTP API latency:

1. Download the free **GeoLite2-Country.mmdb** database from MaxMind.
2. Place it at `data/GeoLite2-Country.mmdb` (or configure `GEOIP_DB_PATH` in `.env`).
3. Relay62 automatically loads the `.mmdb` reader on startup via `app/analytics.py` and falls back cleanly to CDN headers (`CF-IPCountry`, `X-Vercel-IP-Country`) or `Local Network` when absent.
