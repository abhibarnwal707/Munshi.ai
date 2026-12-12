from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from app.api.routes import router as api_router
from app.config import check_startup, get_settings
from app.db import base
from app.domain.models import Site
from app.live.ws import router as live_router
from app.services.events import bus

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format='{"t":"%(asctime)s","lvl":"%(levelname)s","log":"%(name)s","msg":"%(message)s"}')


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    check_startup(s, dict(os.environ))
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", s.google_cloud_project)
    os.environ.setdefault("GOOGLE_CLOUD_LOCATION", s.google_cloud_location)
    os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "true" if s.google_genai_use_vertexai else "false")
    factory = base.init_engine(s.database_url)
    from app.db import migrate
    from app.db.seed import seed
    from app.domain.models import SCHEMA_VERSION, AppMeta

    log = logging.getLogger("munshi")
    if s.demo_mode:
        # demo DB only: a changed demo schema version drops and reseeds the whole database
        version = None
        try:
            async with factory() as db:
                row = await db.get(AppMeta, "schema_version")
                version = row.value if row else None
        except Exception:
            version = None
        if version != SCHEMA_VERSION:
            log.warning("DEMO_MODE: schema %s -> %s, rebuilding the demo database", version, SCHEMA_VERSION)
            await base.drop_all()
        await migrate.upgrade(base.engine())
        async with factory() as db:
            if not (await db.execute(select(func.count(Site.id)))).scalar_one():
                await seed(db)
            if await db.get(AppMeta, "schema_version") is None:
                db.add(AppMeta(key="schema_version", value=SCHEMA_VERSION))
                await db.commit()
    elif not await migrate.is_at_head(base.engine()):
        # never drop data outside demo mode: migrations run in the entrypoint (python -m app.db.migrate)
        log.error("database is not at migration head %s; run `python -m app.db.migrate`", migrate.head())
        raise RuntimeError("database schema is out of date")
    if s.firestore_enabled:
        bus.enable_firestore(s.google_cloud_project)
    yield
    from app.live.ws import drain

    await drain()  # let live sessions write their final usage rows first
    await base.engine().dispose()


app = FastAPI(title="AI Munshi", lifespan=lifespan)

CSP = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline' "
       "https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; "
       "media-src 'self' blob: data:; connect-src 'self' ws: wss:; worker-src 'self' blob:; "
       "frame-ancestors 'none'; base-uri 'self'; object-src 'none'; form-action 'self'")


@app.middleware("http")
async def security_headers(request: Request, call_next: Any) -> Response:
    resp: Response = await call_next(request)
    resp.headers.setdefault("Content-Security-Policy", CSP)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(self), geolocation=(self)")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp
app.include_router(api_router)
app.include_router(live_router)

DIST = Path(os.getenv("FRONTEND_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist"))
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        root = DIST.resolve()
        f = (root / path).resolve()
        # resolve() collapses "..": anything outside dist/ (e.g. /..%2f..%2fproc/self/environ) falls back to the SPA
        if path and f.is_relative_to(root) and f.is_file():
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
