import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.database import Base, get_db
from app.main import app
from app.cache import url_cache, rate_limiter
import app.analytics as analytics_mod


@pytest_asyncio.fixture()
async def test_client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_relay62.db"
    test_engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", future=True)
    TestSessionLocal = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_db():
        async with TestSessionLocal() as session:
            yield session

    monkeypatch.setattr(analytics_mod, "AsyncSessionLocal", TestSessionLocal)

    app.dependency_overrides[get_db] = override_get_db
    url_cache.reset_metrics()
    rate_limiter.reset()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    app.dependency_overrides.clear()
    await test_engine.dispose()
