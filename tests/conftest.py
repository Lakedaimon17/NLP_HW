import re

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from app.db import connect
from app.main import create_app


@pytest.fixture
def wiki(tmp_path, monkeypatch):
    db_path = tmp_path / "wiki.sqlite3"
    monkeypatch.setenv("MINIWIKI_ADMIN_USERNAME", "wiki-admin")
    monkeypatch.setenv("MINIWIKI_ADMIN_PASSWORD", "admin-test-password")
    app = create_app(db_path)
    with TestClient(app) as client:
        # Only the administrator is provisioned in the application; these accounts model other roles.
        password_hash = PasswordHasher().hash("role-test-password")
        with connect(db_path) as db, db:
            db.executemany(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                [("wiki-editor", password_hash, "editor"), ("wiki-reader", password_hash, "reader")],
            )
        yield client


def csrf(response):
    return re.search(r'name="csrf_token" value="([\w-]+)"', response.text).group(1)


def sign_in(client, username, password):
    response = client.get("/login")
    return client.post(
        "/login", data={"username": username, "password": password, "csrf_token": csrf(response)}, follow_redirects=False
    )
