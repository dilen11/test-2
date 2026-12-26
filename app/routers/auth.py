import sqlite3
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request

from app.db import timestamp, transaction
from app.deps import CurrentUser, Db, Token
from app.schemas import LoginIn, RegisterIn, TokenOut, UserOut
from app.security import DUMMY_HASH, hash_password, hash_token, new_token, verify_password

SESSION_LIFETIME = timedelta(days=7)
MAX_FAILED_LOGINS = 10
FAILED_LOGIN_WINDOW = timedelta(minutes=15)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=201, response_model=UserOut)
def register(body: RegisterIn, db: Db):
    password_hash = hash_password(body.password)  # Slow, so done before taking the lock.
    try:
        with transaction(db):
            row = db.execute(
                """INSERT INTO users (email, name, password_hash, created_at)
                   VALUES (?, ?, ?, ?) RETURNING id, email, name, created_at""",
                (body.email, body.name, password_hash, timestamp()),
            ).fetchone()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Email already registered") from None
    return dict(row)


def record_login_attempt(db: sqlite3.Connection, email: str, ip: str) -> None:
    """Limit password guessing, per email and address together.

    Limiting by email alone would let anyone lock a user out. The attempt is
    counted before the password is checked, so parallel guesses can't slip past.
    """
    now = datetime.now(UTC)
    with transaction(db):
        db.execute(
            "DELETE FROM login_attempts WHERE attempted_at <= ?",
            (timestamp(now - FAILED_LOGIN_WINDOW),),
        )
        count = db.execute(
            "SELECT count(*) FROM login_attempts WHERE email = ? AND ip = ?", (email, ip)
        ).fetchone()[0]
        if count >= MAX_FAILED_LOGINS:
            retry_after = str(int(FAILED_LOGIN_WINDOW.total_seconds()))
            raise HTTPException(
                429, "Too many failed logins; try again later", {"Retry-After": retry_after}
            )
        db.execute("INSERT INTO login_attempts VALUES (?, ?, ?)", (email, ip, timestamp(now)))


@router.post("/login", response_model=TokenOut, responses={429: {"description": "Rate limited"}})
def login(body: LoginIn, db: Db, request: Request):
    email, ip = body.email.lower(), request.client.host if request.client else ""
    record_login_attempt(db, email, ip)
    user = db.execute(
        "SELECT id, password_hash FROM users WHERE email = ?", (body.email,)
    ).fetchone()
    password_ok = verify_password(body.password, user["password_hash"] if user else DUMMY_HASH)
    if user is None or not password_ok:
        raise HTTPException(401, "Incorrect email or password")

    token = new_token()
    now = datetime.now(UTC)
    expires_at = timestamp(now + SESSION_LIFETIME)
    with transaction(db):
        db.execute("DELETE FROM login_attempts WHERE email = ? AND ip = ?", (email, ip))
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (timestamp(now),))
        db.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (hash_token(token), user["id"], expires_at),
        )
    return {"token": token, "expires_at": expires_at}


@router.post("/logout", status_code=204)
def logout(db: Db, user: CurrentUser, token: Token):
    with transaction(db):
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return dict(user)
