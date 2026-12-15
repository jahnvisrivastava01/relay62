# Relay62 — High-Throughput URL Shortener & Click Analytics

Relay62 is a full-stack URL shortener and real-time click analytics web application built with **FastAPI**, **SQLAlchemy**, **PostgreSQL**, and a custom responsive frontend. It converts long URLs into compact Base62 slugs or custom aliases, serves fast `302` redirects, and logs visitor telemetry asynchronously in the background.

* **Live Demo:** [https://relay62.onrender.com](https://relay62.onrender.com)


---

## Key Features

* **Base62 Slugs & Custom Aliases:** Generates compact Base62 short codes alongside support for custom aliases and optional link expiration (TTL).
* **URL Validation & Deduplication:** Validates destination URLs/schemes and optionally deduplicates repeated identical URLs.
* **Fast `302` Redirects + Async Analytics:** Redirects visitors immediately while logging device, operating system, browser, referrer, country/GeoIP, and bot/human classification asynchronously via `BackgroundTasks`.
* **Privacy-Safe Daily Unique Visitors:** Computes a daily salted SHA-256 hash (`Date + IP + User-Agent + VISITOR_HASH_SALT`) so daily unique human visitors are counted without storing raw IP addresses.
* **Interactive Analytics Dashboard:** Displays human vs. bot clicks, unique visitors, cache hit/miss stats, redirect latency, local-time click trend charts (`24h`, `7d`, `30d`), and dark/light theme support.

---

## Tech Stack

| Layer | Technologies |
| --- | --- |
| **Backend & API** | Python, FastAPI, Uvicorn, Pydantic |
| **Database & ORM** | PostgreSQL (Supabase), SQLAlchemy (Async), SQLite fallback for local/test runs |
| **Caching & Rate Limiting** | In-memory cache (with optional Redis support) & sliding-window rate limiting |
| **Frontend** | HTML5, CSS3 (Dark/Light themes, responsive layout), Vanilla JavaScript |
| **Deployment** | Render (`render.yaml`) |

---

## Project Structure

```text
relay62_postgres_v4/
├── app/            # FastAPI routes, database models, caching, rate limiting & analytics
├── static/         # Frontend CSS and JavaScript
├── templates/      # Jinja2 HTML templates
├── tests/          # Automated test suite (pytest)
├── benchmarks/     # Performance & load scripts
├── .env.example    # Sample environment variables
├── .gitignore      # Ignores secrets (.env), virtual environments & local DB files
├── render.yaml     # Render service configuration
└── requirements.txt

```

---

## Running Locally

1. **Clone the repository and enter the project folder:**
```bash
git clone https://github.com/jahnvisrivastava01/relay62.git
cd relay62

```


2. **Create and activate a virtual environment, then install dependencies:**
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

```


3. **Configure environment variables:**
Copy `.env.example` to `.env` and fill in your values (wrap `DATABASE_URL` in quotes if your password contains special characters like `#` or `@`):
```env
DATABASE_URL="postgresql://postgres.<project-ref>:<password>@<pooler-host>:5432/postgres"
VISITOR_HASH_SALT=your-long-random-secret-string
BASE62_OFFSET=0
RATE_LIMIT_MAX=15
RATE_LIMIT_WINDOW_SEC=60

```


4. **Start the development server:**
```bash
python -m uvicorn app.main:app --reload --port 8000

```


Open `[http://127.0.0.1:8000](http://127.0.0.1:8000)` in your browser.

---

## Deployment on Render

* **Build Command:** `pip install -r requirements.txt`


* **Start Command:** `python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT`
* **Python Version:** Pin a supported runtime version (such as `3.11.11`) via `.python-version` so dependencies build cleanly with prebuilt wheels.
* **Environment Variables:** Set `DATABASE_URL`, `VISITOR_HASH_SALT`, `BASE62_OFFSET`, `RATE_LIMIT_MAX`, and `RATE_LIMIT_WINDOW_SEC` in Render's service environment settings.



---

*Made by Jahnvi Srivastava*