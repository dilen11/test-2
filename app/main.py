import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.db import migrate
from app.deps import Db
from app.observability import add_request_logging, configure_logging
from app.routers import auth, notes, teams


def create_app(db_path: str) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging()
        migrate(db_path)
        yield

    app = FastAPI(title="Team Notes", version="1.0.0", lifespan=lifespan)
    app.state.db_path = db_path
    add_request_logging(app)
    app.include_router(auth.router)
    app.include_router(teams.router)
    app.include_router(notes.router)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        # FastAPI's default also echoes the input, which can be a password, or
        # malformed text that can't be encoded into a response.
        detail = [{key: e[key] for key in ("type", "loc", "msg")} for e in error.errors()]
        return JSONResponse({"detail": detail}, status_code=422)

    @app.get("/health", tags=["health"])
    def health(db: Db):
        db.execute("SELECT 1 FROM users LIMIT 1")  # Fails if the database is unusable.
        return {"status": "ok"}

    return app


app = create_app(os.environ.get("NOTES_DB", "notes.db"))
