import hashlib
import os
import secrets
import sqlite3
import time
from dataclasses import dataclass
from typing import Annotated

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from app.db import Database

SESSION_COOKIE = "miniwiki_session"
LOGIN_COOKIE = "miniwiki_login_csrf"
SESSION_SECONDS = 8 * 60 * 60
_hasher = PasswordHasher(type=Type.ID)
_basic = HTTPBasic(auto_error=False)


@dataclass(frozen=True)
class User:
    username: str
    role: str

    @property
    def can_write_pages(self) -> bool:
        return self.role in {"admin", "editor"}

    @property
    def public_only(self) -> bool:
        return not self.can_write_pages

    @property
    def can_export(self) -> bool:
        return self.role == "admin"


@dataclass(frozen=True)
class BrowserSession:
    user: User
    csrf_token: str


def _admin_exists(db: sqlite3.Connection) -> bool:
    return db.execute("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1").fetchone() is not None


def bootstrap_admin(db: sqlite3.Connection) -> None:
    if _admin_exists(db):
        return

    username = os.environ.get("MINIWIKI_ADMIN_USERNAME", "")
    password = os.environ.get("MINIWIKI_ADMIN_PASSWORD", "")
    if not username and not password:
        return
    if not username or not password or ":" in username or not username.isascii() or not password.isascii():
        raise RuntimeError("Set both MiniWiki admin variables to ASCII values; username must not contain a colon")

    password_hash = _hasher.hash(password)
    with db:
        # A concurrent startup must neither create a second admin nor overwrite an account.
        inserted = db.execute(
            """
            INSERT INTO users (username, password_hash, role)
            SELECT ?, ?, 'admin' WHERE NOT EXISTS (SELECT 1 FROM users WHERE role = 'admin')
            ON CONFLICT(username) DO NOTHING
            """,
            (username, password_hash),
        )
        if inserted.rowcount == 0 and not _admin_exists(db):
            raise RuntimeError("The configured MiniWiki administrator username is already in use")


def authenticate(db: sqlite3.Connection, username: str, password: str) -> User | None:
    row = db.execute(
        "SELECT username, role, password_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    if row is None:
        return None
    try:
        _hasher.verify(row["password_hash"], password)
    except (VerificationError, InvalidHashError):
        return None
    return User(row["username"], row["role"])


def require_api_user(
    db: Database, credentials: Annotated[HTTPBasicCredentials | None, Depends(_basic)]
) -> User:
    user = None if credentials is None else authenticate(db, credentials.username, credentials.password)
    if user is None:
        raise HTTPException(401, "Требуется вход", headers={"WWW-Authenticate": "Basic"})
    return user


ApiUser = Annotated[User, Depends(require_api_user)]


def require_admin(user: User) -> None:
    if not user.can_export:
        raise HTTPException(403, "Скачивание архива доступно только администратору")


def require_write(user: User) -> None:
    if not user.can_write_pages:
        raise HTTPException(403, "Эта операция доступна только редактору и администратору")


def require_read(user: User, *, is_public: bool) -> None:
    if user.public_only and not is_public:
        raise HTTPException(403, "Страница не видна читателю")


def new_token() -> str:
    return secrets.token_urlsafe(32)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: sqlite3.Connection, user: User, *, previous_token: str | None = None) -> str:
    token = new_token()
    now = int(time.time())
    with db:
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        if previous_token:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(previous_token),))
        db.execute(
            "INSERT INTO sessions (token_hash, username, csrf_token, expires_at) VALUES (?, ?, ?, ?)",
            (_token_hash(token), user.username, new_token(), now + SESSION_SECONDS),
        )
    return token


def close_session(db: sqlite3.Connection, token: str) -> None:
    if token:
        with db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


def require_browser_session(request: Request, db: Database) -> BrowserSession:
    token = request.cookies.get(SESSION_COOKIE, "")
    if token:
        row = db.execute(
            """
            SELECT u.username, u.role, s.csrf_token FROM sessions s JOIN users u USING (username)
            WHERE s.token_hash = ? AND s.expires_at > ?
            """,
            (_token_hash(token), int(time.time())),
        ).fetchone()
        if row is not None:
            return BrowserSession(User(row["username"], row["role"]), row["csrf_token"])
    raise HTTPException(303, headers={"Location": "/login"})


WebSession = Annotated[BrowserSession, Depends(require_browser_session)]


def check_csrf(expected: str, received: str) -> None:
    if not expected or not secrets.compare_digest(expected.encode(), received.encode()):
        raise HTTPException(403, "Проверка формы не пройдена. Обновите страницу и повторите действие.")
