import os

# Test-only credentials (never the real ones, which live in Secret Manager / backend/.env)
os.environ["DEMO_PASSWORD"] = "test-demo-pw"
os.environ["PM_SIGNUP_CODE"] = "test-pm-code"
os.environ["DEMO_MODE"] = "false"  # never inherit backend/.env demo settings
os.environ["DEMO_PIN"] = ""

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()


from collections.abc import AsyncIterator  # noqa: E402
from pathlib import Path  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.db import base  # noqa: E402


@pytest.fixture
async def client(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    from app.db.seed import seed
    from app.main import app

    base.init_engine(f"sqlite+aiosqlite:///{tmp_path / 'api.db'}")
    await base.create_all()
    async with base.session_factory()() as db:
        await seed(db)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c
    await base.engine().dispose()




@pytest.fixture(autouse=True)
def _reset_auth_limits() -> None:
    """In-memory rate-limit and ticket state must not leak between tests."""
    from app import auth

    auth._signups.clear()
    auth._fails.clear()
    auth._tickets.clear()
    from app.live import resume
    from app.services import quota

    quota.ACTIVE.clear()  # single-session lock: a test client teardown can leave it set
    resume.RECENT.clear()
