from conftest import csrf, sign_in


def test_web_create_read_edit_and_delete_with_preview(wiki):
    assert wiki.get("/wiki/docs/nlp", follow_redirects=False).headers["location"] == "/login"
    assert sign_in(wiki, "wiki-editor", "role-test-password").status_code == 303
    initial = wiki.get("/pages/new")
    assert initial.status_code == 200
    form = {"csrf_token": csrf(initial), "path": "/docs/nlp", "title": "NLP", "markdown": "**Первый**"}

    assert wiki.post("/pages/new", data=form | {"csrf_token": "wrong"}).status_code == 403
    preview = wiki.post("/pages/preview", data=form)
    assert preview.status_code == 200
    assert "<strong>Первый</strong>" in preview.text
    assert wiki.get("/wiki/docs/nlp").status_code == 404

    saved = wiki.post("/pages/new", data=form, follow_redirects=False)
    assert saved.status_code == 303
    assert saved.headers["location"].endswith("/wiki/docs/nlp")
    assert "<strong>Первый</strong>" in wiki.get(saved.headers["location"]).text
    assert wiki.post("/pages/new", data=form).status_code == 409

    edit = wiki.get("/pages/edit/docs/nlp")
    assert '<label for="markdown">Markdown</label>' in edit.text
    assert "**Первый**" in edit.text
    saved = wiki.post("/pages/edit/docs/nlp", data=form | {"markdown": "**Второй**"})
    assert "<strong>Второй</strong>" in saved.text
    assert wiki.post("/pages/delete/docs/nlp", data={"csrf_token": "wrong"}).status_code == 403
    assert wiki.post("/pages/delete/docs/nlp", data=form, follow_redirects=False).status_code == 303
    assert wiki.get("/wiki/docs/nlp").status_code == 404


def test_web_reader_cannot_see_private_page_or_submit_edits(wiki):
    for path, tags in [("/docs/public", ["public"]), ("/docs/private", [])]:
        response = wiki.post(
            "/api/pages", auth=("wiki-editor", "role-test-password"), json={"path": path, "title": path, "tags": tags}
        )
        assert response.status_code == 201

    assert sign_in(wiki, "wiki-reader", "role-test-password").status_code == 303
    home = wiki.get("/")
    assert "/docs/public" in home.text and "/docs/private" not in home.text
    assert wiki.get("/wiki/docs/public").status_code == 200
    assert wiki.get("/wiki/docs/private").status_code == 403
    assert wiki.get("/pages/new").status_code == 403
    assert wiki.get("/pages/edit/docs/public").status_code == 403

    form = {"csrf_token": csrf(home), "path": "/docs/attempt", "title": "Нельзя сохранять"}
    for route in ["/pages/new", "/pages/edit/docs/public", "/pages/delete/docs/public", "/pages/preview"]:
        assert wiki.post(route, data=form).status_code == 403


def test_login_logout_and_session_csrf(wiki):
    assert wiki.post("/login", data={"username": "wiki-reader", "password": "wrong", "csrf_token": "wrong"}).status_code == 403
    assert sign_in(wiki, "wiki-reader", "wrong-password").status_code == 401
    signed_in = sign_in(wiki, "wiki-reader", "role-test-password")
    assert signed_in.status_code == 303
    assert "HttpOnly" in signed_in.headers["set-cookie"]
    assert wiki.post("/logout", data={"csrf_token": "wrong"}).status_code == 403
    assert wiki.post("/logout", data={"csrf_token": csrf(wiki.get("/"))}, follow_redirects=False).status_code == 303
    assert wiki.get("/", follow_redirects=False).headers["location"] == "/login"
