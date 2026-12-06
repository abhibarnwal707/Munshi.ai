"""Alembic environment: URL from app settings (DATABASE_URL), metadata from app.domain.models."""

import asyncio

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from app.config import get_settings
from app.domain.models import Base

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    return config.attributes.get("url") or get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True, render_as_batch=True,
                      dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    eng = create_async_engine(_url(), poolclass=pool.NullPool)
    async with eng.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await eng.dispose()


def run_migrations_online() -> None:
    conn = config.attributes.get("connection")
    if conn is not None:  # called from app code with a live sync connection
        do_run_migrations(conn)
    else:
        asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
