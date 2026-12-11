import sqlite3

import pytest
from argon2 import PasswordHasher, Type
from conftest import csrf, sign_in
from fastapi.testclient import TestClient

from app.auth import LOGIN_COOKIE, SESSION_COOKIE, User, create_session
from app.db import connect, initialize
from app.main import create_app

ACCOUNTS = [
    pytest.param("wiki-admin", "admin-test-password", True, id="admin"),
    pytest.param("wiki-editor", "role-test-password", True, id="editor"),
    pytest.param("wiki-reader", "role-test-password", False, id="reader"),
]


@pytest.mark.parametrize("username,password,can_write", ACCOUNTS)
def test_login_logout_and_page_policy_for_each_role(wiki, username, password, can_write):
    admin = ("wiki-admin", "admin-test-password")
    for path, tags in (("/docs/public", ["public"]), ("/docs/private", [])):
        assert wiki.post("/api/pages", auth=admin, json={"path": path, "title": path, "tags": tags}).status_code == 201

    assert sign_in(wiki, username, password).status_code == 303
    assert wiki.get("/wiki/docs/public").status_code == 200
    assert wiki.get("/wiki/docs/private").status_code == (200 if can_write else 403)
    assert wiki.get("/api/pages/docs/private", auth=(username, password)).status_code == (200 if can_write else 403)
    assert wiki.get("/pages/new").status_code == (200 if can_write else 403)
    assert wiki.patch(
        "/api/pages/docs/public", auth=(username, password), json={"title": "Updated"}
    ).status_code == (200 if can_write else 403)
    assert wiki.post(
        "/api/markdown/preview", auth=(username, password), json={"markdown": "**Preview**"}
    ).status_code == (200 if can_write else 403)

    token = wiki.cookies[SESSION_COOKIE]
    response = wiki.post("/logout", data={"csrf_token": csrf(wiki.get("/"))}, follow_redirects=False)
    assert response.status_code == 303
    assert SESSION_COOKIE not in wiki.cookies
    wiki.cookies.set(SESSION_COOKIE, token)
    assert wiki.get("/", follow_redirects=False).headers["location"] == "/login"


def test_relogin_revokes_previous_session_and_expired_session_is_refused(wiki):
    assert sign_in(wiki, "wiki-reader", "role-test-password").status_code == 303
    old_token = wiki.cookies[SESSION_COOKIE]
    assert sign_in(wiki, "wiki-editor", "role-test-password").status_code == 303
    current_token = wiki.cookies[SESSION_COOKIE]
    assert current_token != old_token
    assert wiki.get("/pages/new").status_code == 200

    wiki.cookies.clear()
    wiki.cookies.set(SESSION_COOKIE, old_token)
    assert wiki.get("/", follow_redirects=False).headers["location"] == "/login"
    with connect(wiki.app.state.database_path) as db, db:
        db.execute("UPDATE sessions SET expires_at = 0")
    wiki.cookies.clear()
    wiki.cookies.set(SESSION_COOKIE, current_token)
    assert wiki.get("/", follow_redirects=False).headers["location"] == "/login"


def test_failed_session_replacement_keeps_the_previous_session(wiki):
    assert sign_in(wiki, "wiki-reader", "role-test-password").status_code == 303
    with connect(wiki.app.state.database_path) as db, pytest.raises(sqlite3.IntegrityError):
        create_session(db, User("missing-user", "reader"), previous_token=wiki.cookies[SESSION_COOKIE])
    assert wiki.get("/", follow_redirects=False).status_code == 200


def test_incorrect_login_discloses_neither_account_existence_nor_input(wiki):
    wrong_password = "incorrect-test-password"
    existing = sign_in(wiki, "wiki-reader", wrong_password)
    missing = sign_in(wiki, "unknown-test-user", wrong_password)
    for response in (existing, missing):
        assert response.status_code == 401
        assert "Имя пользователя или пароль не подошли." in response.text
        assert SESSION_COOKIE not in wiki.cookies
        assert wrong_password not in response.text
        assert "unknown-test-user" not in response.text


def test_https_login_and_session_cookies_have_expected_flags(tmp_path, monkeypatch):
    monkeypatch.setenv("MINIWIKI_ADMIN_USERNAME", "wiki-admin")
    monkeypatch.setenv("MINIWIKI_ADMIN_PASSWORD", "admin-test-password")
    with TestClient(create_app(tmp_path / "https.sqlite3"), base_url="https://testserver") as client:
        form = client.get("/login")
        assert LOGIN_COOKIE in form.headers["set-cookie"]
        signed_in = client.post(
            "/login",
            data={"username": "wiki-admin", "password": "admin-test-password", "csrf_token": csrf(form)},
            follow_redirects=False,
        )
        assert signed_in.status_code == 303
        session_cookie = next(value for value in signed_in.headers.get_list("set-cookie") if value.startswith(SESSION_COOKIE))
        for header in (form.headers["set-cookie"], session_cookie):
            assert "HttpOnly" in header and "Secure" in header and "samesite=lax" in header.lower()


def test_start_without_admin_configuration_does_not_create_an_account(tmp_path, monkeypatch):
    monkeypatch.delenv("MINIWIKI_ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("MINIWIKI_ADMIN_PASSWORD", raising=False)
    path = tmp_path / "wiki.sqlite3"
    with TestClient(create_app(path)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/tree").status_code == 401
    with connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


@pytest.mark.parametrize("variable", ["MINIWIKI_ADMIN_USERNAME", "MINIWIKI_ADMIN_PASSWORD"])
def test_incomplete_admin_configuration_fails_without_exposing_values(tmp_path, monkeypatch, variable):
    monkeypatch.delenv("MINIWIKI_ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("MINIWIKI_ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv(variable, "private-test-value")
    with (
        pytest.raises(RuntimeError, match="Set both MiniWiki admin variables") as error,
        TestClient(create_app(tmp_path / "incomplete.sqlite3")),
    ):
        pass
    assert "private-test-value" not in str(error.value)


def test_admin_bootstrap_does_not_change_existing_editors_or_readers(tmp_path, monkeypatch):
    path = tmp_path / "wiki.sqlite3"
    initialize(path)
    password_hash = PasswordHasher(type=Type.ID).hash("role-test-password")
    users = [("existing-editor", password_hash, "editor"), ("existing-reader", password_hash, "reader")]
    with connect(path) as db, db:
        db.executemany("INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)", users)

    monkeypatch.setenv("MINIWIKI_ADMIN_USERNAME", "existing-editor")
    monkeypatch.setenv("MINIWIKI_ADMIN_PASSWORD", "new-admin-test-password")
    with (
        pytest.raises(RuntimeError, match="username is already in use") as error,
        TestClient(create_app(path)),
    ):
        pass
    assert "existing-editor" not in str(error.value)
    assert "new-admin-test-password" not in str(error.value)
    with connect(path) as db:
        assert [tuple(row) for row in db.execute("SELECT * FROM users ORDER BY username")] == users

    monkeypatch.setenv("MINIWIKI_ADMIN_USERNAME", "fresh-admin")
    with TestClient(create_app(path)) as client:
        assert client.get("/api/tree", auth=("fresh-admin", "new-admin-test-password")).status_code == 200
    with connect(path) as db:
        assert [tuple(row) for row in db.execute("SELECT * FROM users WHERE role != 'admin' ORDER BY username")] == users
