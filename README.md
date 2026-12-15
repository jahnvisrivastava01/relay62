# Relay62 — High-Throughput Distributed URL Shortener & Click Analytics

Relay62 is a read-heavy URL shortening and real-time click analytics service engineered with **FastAPI**, **PostgreSQL (Supabase/Neon)** + SQLite fallback, **Base62 encoding**, **Hybrid Cache-Aside caching** (Upstash Redis or in-memory TTL), **Lua-scripted atomic Sliding Window rate limiting**, and **privacy-safe background click analytics**.

---

## System Architecture & Request Flow

```mermaid
flowchart LR
    Client([Client / Browser])

    subgraph WritePath ["Write Path: POST /api/shorten"]
        RL["Sliding Window Rate Limiter<br/>(Atomic Redis Lua ZSET / Memory)"]
        VAL["URL Safety & Canonicalizer<br/>(Blocks javascript:/data:/SSRF)"]
        DEDUPE{"Deduplicate<br/>Normalized URL?"}
        B62["Base62 Encoder / Alias Check<br/>(1–6 char zero-collision slug)"]
    end

    subgraph ReadPath ["Read Path: GET /{short_code}"]
        CACHE{"Cache-Aside Lookup<br/>(Upstash Redis / TTLCache)"}
        TTL{"Expired<br/>TTL?"}
        DB[("PostgreSQL (Supabase / Neon)<br/>or SQLite Async")]
        REDIR["302 Found Redirect<br/>(Cache-Control: no-store)"]
        BG["FastAPI BackgroundTasks<br/>(Salted Daily Hash, Bot Filter, GeoIP MMDB, UA/Referer)"]
    end

    Client -->|POST /api/shorten| RL
    RL -->|429 Too Many Requests| Client
    RL -->|Allowed| VAL --> DEDUPE
    DEDUPE -->|Hit: 200 OK| Client
    DEDUPE -->|Miss| B62 --> DB
    B62 -->|Warm Cache| CACHE
    B62 -->|201 Created| Client

    Client -->|GET /:code| CACHE
    CACHE -->|Hit| TTL
    CACHE -->|Miss| DB --> TTL
    TTL -->|Expired: 410 Gone| Client
    TTL -->|Valid| REDIR -->|Sub-ms Redirect| Client
    REDIR -.->|Non-blocking| BG -.-> DB
```

---

## Connecting PostgreSQL (Supabase / Neon)

1. Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
2. Add your PostgreSQL connection string in `.env`:
   ```env
   DATABASE_URL=postgresql+asyncpg://USER:PASSWORD@HOST:5432/postgres
   ```
   *(Supports `postgres://`, `postgresql://`, `postgresql+asyncpg://`, `?sslmode=require`, and Supabase PgBouncer port `6543` automatically.)*
3. Start the server—tables and composite indexes `(short_code, clicked_at)` are created automatically on startup, and the top bar badge switches to **`PostgreSQL + Memory Cache`** (or **`PostgreSQL + Redis`** when `REDIS_URL` is set).

---

## Quickstart & Verification

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Run automated pytest suite
pytest -v

# Start the server
uvicorn app.main:app --reload --port 8000
```
