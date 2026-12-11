import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Request

SCHEMA_VERSION = 1
SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS pages (
    path TEXT NOT NULL PRIMARY KEY,
    title TEXT NOT NULL,
    markdown TEXT NOT NULL
)
""",
    """
CREATE TABLE IF NOT EXISTS page_tags (
    page_path TEXT NOT NULL REFERENCES pages(path) ON UPDATE CASCADE ON DELETE CASCADE,
    tag TEXT NOT NULL,
    PRIMARY KEY (page_path, tag)
)
""",
    "CREATE INDEX IF NOT EXISTS page_tags_by_tag ON page_tags (tag, page_path)",
    """
CREATE TABLE IF NOT EXISTS users (
    username TEXT NOT NULL PRIMARY KEY,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'editor', 'reader'))
)
""",
    """
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT NOT NULL PRIMARY KEY,
    username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    expires_at INTEGER NOT NULL
)
""",
)


def fold_text(text: str) -> str:
    return unicodedata.normalize("NFC", text.casefold())


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    # FastAPI dependencies and synchronous endpoints can run on different workers.
    connection = sqlite3.connect(path, check_same_thread=False)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.create_function("fold_text", 1, fold_text, deterministic=True)
        yield connection
    finally:
        connection.close()


def initialize(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return
        if version != 0:
            raise RuntimeError(f"Unsupported SQLite schema version: {version}")

        for statement in SCHEMA:
            connection.execute(statement)

        columns = {row["name"] for row in connection.execute("PRAGMA table_info(pages)")}
        if "is_public" in columns:
            connection.execute("INSERT INTO page_tags SELECT path, 'public' FROM pages WHERE is_public = 1")
            connection.execute("ALTER TABLE pages DROP COLUMN is_public")
        connection.execute("PRAGMA user_version = 1")


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    with connect(request.app.state.database_path) as connection:
        yield connection


Database = Annotated[sqlite3.Connection, Depends(get_db)]
