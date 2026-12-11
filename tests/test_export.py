from io import BytesIO
from zipfile import ZipFile

import pytest
from conftest import sign_in

ADMIN = ("wiki-admin", "admin-test-password")
EDITOR = ("wiki-editor", "role-test-password")
READER = ("wiki-reader", "role-test-password")


@pytest.mark.parametrize("route", ["/api/export", "/export"])
def test_admin_downloads_all_original_pages_with_safe_relative_names(wiki, route):
    samples = [
        ("/docs", "# Каталог\r\n", ["public"], "docs.md"),
        ("/docs/nlp", '**Текст**\n\n<span data-note="sample">HTML</span>\n', [], "docs/nlp.md"),
        ("/документы/пустая", "", [], "документы/пустая.md"),
        ("/notes", "Первый файл", [], "notes~page.md"),
        ("/notes.md/chapter", "Вложенный файл", [], "notes.md/chapter.md"),
    ]
    for path, markdown, tags, _ in samples:
        assert wiki.post(
            "/api/pages", auth=ADMIN, json={"path": path, "title": path, "markdown": markdown, "tags": tags}
        ).status_code == 201

    if route == "/export":
        assert sign_in(wiki, *ADMIN).status_code == 303
        assert "Скачать ZIP" in wiki.get("/").text
        response = wiki.get(route)
    else:
        response = wiki.get(route, auth=ADMIN)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"] == 'attachment; filename="miniwiki.zip"'
    assert response.headers["cache-control"] == "no-store"
    assert int(response.headers["content-length"]) == len(response.content)
    with ZipFile(BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        expected = {name: markdown.encode("utf-8") for _, markdown, _, name in samples}
        assert len(archive.namelist()) == len(samples)
        assert {name: archive.read(name) for name in archive.namelist()} == expected


@pytest.mark.parametrize("account", [EDITOR, READER], ids=["editor", "reader"])
def test_export_requires_admin_on_both_routes(wiki, account, monkeypatch):
    def forbidden_snapshot(_db):
        pytest.fail("The export accessed page data before checking the administrator role")

    monkeypatch.setattr("app.export.export_snapshot", forbidden_snapshot)
    assert wiki.get("/api/export", auth=account).status_code == 403
    assert sign_in(wiki, *account).status_code == 303
    assert "Скачать ZIP" not in wiki.get("/").text
    assert wiki.get("/export").status_code == 403


def test_export_guest_auth_empty_zip_and_openapi(wiki):
    anonymous = wiki.get("/api/export")
    assert anonymous.status_code == 401
    assert anonymous.headers["www-authenticate"] == "Basic"
    web = wiki.get("/export", follow_redirects=False)
    assert web.status_code == 303 and web.headers["location"] == "/login"

    response = wiki.get("/api/export", auth=ADMIN)
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as archive:
        assert archive.namelist() == []

    operation = wiki.get("/openapi.json").json()["paths"]["/api/export"]["get"]
    assert operation["security"] == [{"HTTPBasic": []}]
    assert set(operation["responses"]) == {"200", "401", "403"}
    success = operation["responses"]["200"]
    assert success["content"] == {"application/zip": {"schema": {"type": "string", "format": "binary"}}}
    assert "Content-Disposition" in success["headers"]
