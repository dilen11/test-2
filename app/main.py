import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import migrate
from app.routers import auth, notes, teams


def create_app(db_path: str) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        migrate(db_path)
        yield

    app = FastAPI(title="Team Notes", version="1.0.0", lifespan=lifespan)
    app.state.db_path = db_path
    app.include_router(auth.router)
    app.include_router(teams.router)
    app.include_router(notes.router)

    @app.get("/health", tags=["health"])
    def health():
        return {"status": "ok"}

    return app


app = create_app(os.environ.get("NOTES_DB", "notes.db"))
