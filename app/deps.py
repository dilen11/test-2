"""Dependencies shared by the routers."""

import sqlite3
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.db import connect, timestamp
from app.security import hash_token

MAX_ID = 2**63 - 1  # SQLite's largest integer; anything bigger would be a 500.
Id = Annotated[int, Path(ge=1, le=MAX_ID)]


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


Db = Annotated[sqlite3.Connection, Depends(get_db)]

_bearer = HTTPBearer(auto_error=False)


def get_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    if credentials is None:
        raise HTTPException(401, "Missing bearer token", {"WWW-Authenticate": "Bearer"})
    return credentials.credentials


Token = Annotated[str, Depends(get_token)]


def get_current_user(db: Db, token: Token) -> sqlite3.Row:
    user = db.execute(
        """SELECT u.id, u.email, u.name, u.created_at
           FROM sessions s JOIN users u ON u.id = s.user_id
           WHERE s.token_hash = ? AND s.expires_at > ?""",
        (hash_token(token), timestamp()),
    ).fetchone()
    if user is None:
        raise HTTPException(401, "Invalid or expired token", {"WWW-Authenticate": "Bearer"})
    return user


CurrentUser = Annotated[sqlite3.Row, Depends(get_current_user)]
