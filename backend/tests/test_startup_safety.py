"""Destructive paths are unreachable outside demo mode; unsafe production settings refuse to start."""

import httpx
import pytest

from app.config import Settings, check_startup, get_settings

PW = "test-demo-pw"


async def _hdr(c: httpx.AsyncClient, email: str) -> dict[str, str]:
    r = await c.post("/api/auth/login", json={"email": email, "password": PW})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_startup_checks() -> None:
    with pytest.raises(RuntimeError):
        check_startup(Settings(demo_mode=True, demo_pin="1027"), {})
    with pytest.raises(RuntimeError):
        check_startup(Settings(demo_mode=True, demo_pin=""), {})
    with pytest.raises(RuntimeError):
        check_startup(Settings(auth_secret="dev-only-change-me"), {"K_SERVICE": "munshi"})
    check_startup(Settings(demo_mode=True, demo_pin="x9-long-secret"), {"K_SERVICE": ""})
    check_startup(Settings(auth_secret="real-secret"), {"K_SERVICE": "munshi"})


async def test_reset_is_locked_down(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    pm = await _hdr(client, "anita@munshi.demo")
    sup = await _hdr(client, "ramesh@munshi.demo")
    monkeypatch.setattr(s, "demo_mode", False)
    monkeypatch.setattr(s, "demo_pin", "s3cret-pin")
    assert (await client.post("/api/demo/reset", json={"pin": "s3cret-pin"}, headers=pm)).status_code == 404
    monkeypatch.setattr(s, "demo_mode", True)
    assert (await client.post("/api/demo/reset", json={"pin": "s3cret-pin"}, headers=sup)).status_code == 403
    assert (await client.post("/api/demo/reset", json={"pin": "1027"}, headers=pm)).status_code == 403
    monkeypatch.setattr(s, "demo_pin", "1027")  # a default pin never works, even if it matches
    assert (await client.post("/api/demo/reset", json={"pin": "1027"}, headers=pm)).status_code == 403
    monkeypatch.setattr(s, "demo_pin", "s3cret-pin")
    r = await client.post("/api/demo/reset", json={"pin": "s3cret-pin"}, headers=pm)
    assert r.status_code == 200


async def test_migrations_match_models(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The Alembic head creates exactly the tables the models define (no drift)."""
    from sqlalchemy import inspect
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.db import migrate
    from app.domain.models import Base

    eng = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'm.db'}")
    await migrate.upgrade(eng)
    assert await migrate.is_at_head(eng)
    async with eng.connect() as conn:
        tables = set(await conn.run_sync(lambda c: inspect(c).get_table_names()))
    await eng.dispose()
    assert tables - {"alembic_version"} == set(Base.metadata.tables)


async def test_spa_route_cannot_escape_dist(client: httpx.AsyncClient) -> None:
    """Encoded ../ in the SPA catch-all must never serve files outside frontend/dist."""
    from app.main import DIST
    if not DIST.exists():
        pytest.skip("frontend/dist not built")
    for p in ("/..%2f..%2fbackend%2fpyproject.toml", "/%2e%2e/%2e%2e/backend/pyproject.toml",
              "/..%2f..%2f..%2f..%2f..%2fetc%2fpasswd"):
        r = await client.get(p)
        assert "[project]" not in r.text and "root:" not in r.text, p
