from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.domain.models import Base

_engine: AsyncEngine | None = None
_factory: async_sessionmaker[AsyncSession] | None = None


def init_engine(url: str) -> async_sessionmaker[AsyncSession]:
    global _engine, _factory
    kwargs = {} if url.startswith("sqlite") else {"pool_size": 5, "max_overflow": 5, "pool_pre_ping": True}
    _engine = create_async_engine(url, **kwargs)
    _factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _factory


def session_factory() -> async_sessionmaker[AsyncSession]:
    if _factory is None:
        raise RuntimeError("init_engine() not called")
    return _factory


async def create_all(engine: AsyncEngine | None = None) -> None:
    eng = engine or _engine
    assert eng is not None
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def drop_all(engine: AsyncEngine | None = None) -> None:
    """Drop EVERY table in the database (reflected), including ones from older schema versions."""

    eng = engine or _engine
    assert eng is not None

    async with eng.begin() as conn:
        await conn.run_sync(drop_everything_sync)


def drop_everything_sync(conn: Any) -> None:
    """Demo-only: remove every table. Postgres drops each with CASCADE (FK cycles such as sites <-> users can't be
    ordered); SQLite doesn't enforce FKs here, so a plain reflected drop works."""
    from sqlalchemy import MetaData, inspect, text

    if conn.dialect.name == "postgresql":
        for t in inspect(conn).get_table_names():
            conn.execute(text(f'DROP TABLE IF EXISTS "{t}" CASCADE'))
        return
    import warnings

    live = MetaData()
    live.reflect(bind=conn)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # "can't sort tables for DROP" on the FK cycle: harmless on SQLite
        live.drop_all(bind=conn)


def engine() -> AsyncEngine:
    assert _engine is not None
    return _engine


async def get_session() -> AsyncIterator[AsyncSession]:
    async with session_factory()() as s:
        yield s
