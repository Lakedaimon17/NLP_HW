EDITOR = ("wiki-editor", "role-test-password")
READER = ("wiki-reader", "role-test-password")
ADMIN = ("wiki-admin", "admin-test-password")
URL = "/api/pages/docs/nlp"
PAGE = {"path": "/docs/nlp", "title": "NLP", "markdown": "**Текст**"}


def test_api_crud_conflict_and_independent_child(wiki):
    assert wiki.post("/api/pages", json=PAGE, auth=EDITOR).status_code == 201
    assert wiki.post("/api/pages", json=PAGE, auth=ADMIN).status_code == 409
    assert wiki.post("/api/pages", json=PAGE | {"path": "/docs/nlp/intro"}, auth=EDITOR).status_code == 201

    page = wiki.get(URL, auth=ADMIN)
    assert page.status_code == 200
    assert page.json()["path"] == "/docs/nlp"
    assert page.json()["html"] == "<p><strong>Текст</strong></p>\n"

    assert wiki.patch(URL, auth=EDITOR, json={"path": "/docs/nlp/intro"}).status_code == 409
    edited = wiki.patch(URL, auth=EDITOR, json={"path": "/docs/renamed", "title": "Обновлено"})
    assert edited.status_code == 200
    assert edited.json()["markdown"] == PAGE["markdown"]
    assert wiki.get(URL, auth=EDITOR).status_code == 404

    removed = wiki.delete("/api/pages/docs/renamed", auth=EDITOR)
    assert (removed.status_code, removed.content) == (204, b"")
    assert wiki.get("/api/pages/docs/renamed", auth=EDITOR).status_code == 404
    assert wiki.get(URL + "/intro", auth=EDITOR).status_code == 200


def test_api_auth_visibility_and_roles(wiki):
    assert wiki.post("/api/pages", json=PAGE, auth=EDITOR).status_code == 201
    denied = wiki.get(URL)
    assert denied.status_code == 401
    assert denied.headers["WWW-Authenticate"] == "Basic"
    assert wiki.get(URL, auth=(ADMIN[0], "wrong-password")).status_code == 401
    assert wiki.get(URL, auth=READER).status_code == 403
    assert wiki.post("/api/pages", json=PAGE, auth=READER).status_code == 403
    assert wiki.patch(URL, auth=READER, json={"title": "Не сохраняется"}).status_code == 403
    assert wiki.delete(URL, auth=READER).status_code == 403
    assert wiki.post("/api/markdown/preview", auth=READER, json={"markdown": "test"}).status_code == 403

    assert wiki.patch(URL, auth=EDITOR, json={"tags": ["public"]}).status_code == 200
    visible = wiki.get(URL, auth=READER)
    assert visible.status_code == 200
    assert visible.json()["tags"] == ["public"]
    assert wiki.patch(URL, auth=EDITOR, json={"tags": []}).status_code == 200
    assert wiki.get(URL, auth=READER).status_code == 403


def test_api_validation_normalization_and_openapi(wiki):
    assert wiki.post("/api/pages", auth=EDITOR, json=PAGE | {"path": "/docs//nlp"}).status_code == 422
    assert wiki.post("/api/pages", auth=EDITOR, json=PAGE | {"title": " "}).status_code == 422
    assert wiki.post("/api/pages", auth=EDITOR, json=PAGE | {"path": "/docs/café"}).status_code == 201
    assert wiki.post("/api/pages", auth=EDITOR, json=PAGE | {"path": "/docs/cafe\u0301"}).status_code == 409
    assert wiki.get("/api/pages/docs/cafe\u0301", auth=EDITOR).json()["path"] == "/docs/café"
    invalid_route = wiki.get("/api/pages/docs//nlp", auth=EDITOR)
    assert invalid_route.status_code == 422
    assert invalid_route.json()["detail"][0]["loc"] == ["path", "path"]

    schema = wiki.get("/openapi.json").json()
    paths = schema["paths"]
    assert set(paths["/api/pages/{path}"]) == {"get", "patch", "delete"}
    assert paths["/api/pages"]["post"]["security"] == [{"HTTPBasic": []}]
    assert set(paths["/api/pages"]["post"]["responses"]) == {"201", "401", "403", "409", "422"}
    assert "200" in paths["/api/markdown/preview"]["post"]["responses"]
    assert schema["components"]["schemas"]["PageCreate"]["examples"][0]["path"] == "/docs/nlp"
    assert "security" not in paths["/health"]["get"]
