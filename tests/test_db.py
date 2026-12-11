from fastapi.testclient import TestClient

from app.db import connect, initialize
from app.main import create_app


def test_reopening_database_preserves_page_and_admin_password(tmp_path, monkeypatch):
    path = tmp_path / "data" / "wiki.sqlite3"
    monkeypatch.setenv("MINIWIKI_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("MINIWIKI_ADMIN_PASSWORD", "first-test-password")
    auth = ("admin", "first-test-password")
    with TestClient(create_app(path)) as first:
        response = first.post("/api/pages", auth=auth, json={"path": "/docs/nlp", "title": "NLP", "markdown": "Пример"})
        assert response.status_code == 201

    with connect(path) as db:
        password_hash = db.execute("SELECT password_hash FROM users WHERE username = ?", (auth[0],)).fetchone()[0]
        assert password_hash.startswith("$argon2id$")
        assert auth[1] not in password_hash

    monkeypatch.setenv("MINIWIKI_ADMIN_USERNAME", "another-admin")
    monkeypatch.setenv("MINIWIKI_ADMIN_PASSWORD", "second-test-password")
    with TestClient(create_app(path)) as second:
        response = second.get("/api/pages/docs/nlp", auth=auth)
        assert response.status_code == 200
        assert response.json()["markdown"] == "Пример"
        assert second.get("/api/pages/docs/nlp", auth=("admin", "second-test-password")).status_code == 401
        assert second.get("/api/pages/docs/nlp", auth=("another-admin", "second-test-password")).status_code == 401
    with connect(path) as db:
        assert [tuple(row) for row in db.execute("SELECT username, password_hash FROM users WHERE role = 'admin'")] == [
            ("admin", password_hash)
        ]


def test_migration_preserves_public_visibility_and_is_repeatable(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    with connect(path) as db, db:
        db.execute(
            """
            CREATE TABLE pages (
                path TEXT NOT NULL PRIMARY KEY,
                title TEXT NOT NULL,
                markdown TEXT NOT NULL,
                is_public INTEGER NOT NULL CHECK (is_public IN (0, 1))
            )
            """
        )
        db.executemany(
            "INSERT INTO pages VALUES (?, ?, ?, ?)",
            [("/docs/nlp", "NLP", "Markdown", 1), ("/docs/private", "Private", "Hidden", 0)],
        )

    initialize(path)
    initialize(path)

    with connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert [tuple(row) for row in db.execute("SELECT page_path, tag FROM page_tags")] == [("/docs/nlp", "public")]
        assert db.execute("SELECT markdown FROM pages WHERE path = '/docs/nlp'").fetchone()[0] == "Markdown"
        assert db.execute("SELECT title FROM pages WHERE path = '/docs/private'").fetchone()[0] == "Private"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
