from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from app.api.routes import router as api_router
from app.config import get_settings
from app.db import base
from app.domain.models import Site
from app.live.ws import router as live_router
from app.services.events import bus

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format='{"t":"%(asctime)s","lvl":"%(levelname)s","log":"%(name)s","msg":"%(message)s"}')


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", s.google_cloud_project)
    os.environ.setdefault("GOOGLE_CLOUD_LOCATION", s.google_cloud_location)
    os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "true" if s.google_genai_use_vertexai else "false")
    factory = base.init_engine(s.database_url)
    await base.create_all()
    async with factory() as db:
        if not (await db.execute(select(func.count(Site.id)))).scalar_one():
            from app.db.seed import seed

            await seed(db)
    if s.firestore_enabled:
        bus.enable_firestore(s.google_cloud_project)
    yield
    await base.engine().dispose()


app = FastAPI(title="AI Munshi", lifespan=lifespan)
app.include_router(api_router)
app.include_router(live_router)

DIST = Path(os.getenv("FRONTEND_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist"))
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        f = DIST / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
