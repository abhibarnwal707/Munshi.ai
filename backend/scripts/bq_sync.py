"""One-off ledger -> BigQuery sync (de-identified).  uv run python scripts/bq_sync.py"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.db import base  # noqa: E402
from app.services import analytics  # noqa: E402


async def main() -> None:
    base.init_engine(get_settings().database_url)
    print(await analytics.sync_ledger())
    await base.engine().dispose()

asyncio.run(main())
