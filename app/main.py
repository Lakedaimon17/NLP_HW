import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from app import api, web
from app.auth import bootstrap_admin
from app.db import connect, initialize


@dataclass(frozen=True)
class HealthResponse:
    status: Literal["ok"]


def health() -> HealthResponse:
    """Return the service status without requiring authentication."""
    return HealthResponse(status="ok")


def prepare_database(path: Path) -> None:
    initialize(path)
    with connect(path) as connection:
        bootstrap_admin(connection)


def create_app(database_path: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await run_in_threadpool(prepare_database, app.state.database_path)
        yield

    app = FastAPI(title="MiniWiki", lifespan=lifespan)
    app.state.database_path = database_path or Path(os.environ.get("MINIWIKI_DB_PATH", "data/miniwiki.sqlite3"))

    @app.middleware("http")
    async def prevent_private_caching(request: Request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.mount("/static", StaticFiles(directory=Path(__file__).with_name("static")), name="static")
    app.get("/health", summary="Check that MiniWiki is running")(health)
    app.include_router(api.router)
    app.include_router(web.router)
    return app


app = create_app()
