"""Schema migrations (Alembic). Run at container start: `python -m app.db.migrate`.

A database created by the old create_all() path (tables but no alembic_version) is stamped at the baseline
first, then upgraded, so existing deployments move onto Alembic without data loss.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from alembic import command

log = logging.getLogger("munshi.migrate")
INI = Path(__file__).resolve().parents[2] / "alembic.ini"
BASELINE = "0001"


def _cfg(conn: Connection | None = None) -> Config:
    cfg = Config(str(INI))
    cfg.set_main_option("script_location", str(INI.parent / "alembic"))
    if conn is not None:
        cfg.attributes["connection"] = conn
    return cfg


def head() -> str:
    h = ScriptDirectory.from_config(_cfg()).get_current_head()
    assert h is not None
    return h


def _current(conn: Connection) -> str | None:
    return MigrationContext.configure(conn).get_current_revision()


def _upgrade(conn: Connection) -> None:
    tables = set(inspect(conn).get_table_names())
    cfg = _cfg(conn)
    if "alembic_version" not in tables and "sites" in tables:
        log.warning("legacy schema without alembic_version: stamping baseline %s", BASELINE)
        command.stamp(cfg, BASELINE)
    command.upgrade(cfg, "head")


async def upgrade(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.run_sync(_upgrade)


async def is_at_head(engine: AsyncEngine) -> bool:
    async with engine.connect() as conn:
        return await conn.run_sync(_current) == head()


async def _main() -> None:
    from app.config import get_settings

    eng = create_async_engine(get_settings().database_url)
    try:
        await upgrade(eng)
        log.info("database at %s", head())
    finally:
        await eng.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_main())
