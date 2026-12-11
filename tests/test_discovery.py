from conftest import csrf, sign_in

EDITOR = ("wiki-editor", "role-test-password")
READER = ("wiki-reader", "role-test-password")


def add_page(wiki, path, title, *, markdown="", tags=()):
    response = wiki.post(
        "/api/pages", auth=EDITOR, json={"path": path, "title": title, "markdown": markdown, "tags": tags}
    )
    assert response.status_code == 201
    return response.json()


def paths(response):
    assert response.status_code == 200
    return [page["path"] for page in response.json()]


def test_search_by_title_and_markdown_separately_and_combine_with_tag(wiki):
    add_page(wiki, "/docs/nlp", "Морфология", markdown="Основы языка", tags=["NLP", "public"])
    add_page(wiki, "/docs/syntax", "Синтаксис", markdown="**Грамматика** предложения", tags=["public"])
    add_page(wiki, "/notes/grammar", "Заметки", markdown="Грамматика текста", tags=["nlp"])
    add_page(wiki, "/notes/rate", "Доля 10%", markdown="Пример", tags=["nlp"])

    assert paths(wiki.get("/api/pages", auth=EDITOR, params={"q": "МОРФОЛОГИЯ"})) == ["/docs/nlp"]
    assert paths(wiki.get("/api/pages", auth=EDITOR, params={"q": "ГРАММАТИКА"})) == ["/docs/syntax", "/notes/grammar"]
    assert paths(wiki.get("/api/pages", auth=EDITOR, params={"tag": " NLP "})) == ["/docs/nlp", "/notes/grammar", "/notes/rate"]
    assert paths(wiki.get("/api/pages", auth=EDITOR, params={"q": "грамматика", "tag": "nlp"})) == ["/notes/grammar"]
    assert paths(wiki.get("/api/pages", auth=EDITOR, params={"q": "%"})) == ["/notes/rate"]
    assert paths(wiki.get("/api/pages", auth=EDITOR, params={"q": "нет совпадения"})) == []

    assert wiki.get("/api/pages").status_code == 401
    assert paths(wiki.get("/api/pages", auth=READER, params={"q": "грамматика"})) == ["/docs/syntax"]
    assert paths(wiki.get("/api/pages", auth=READER, params={"tag": "NLP"})) == ["/docs/nlp"]
    assert "markdown" not in wiki.get("/api/pages", auth=READER).json()[0]


def test_tags_are_normalized_and_follow_a_rename_and_delete(wiki):
    page = add_page(wiki, "/docs/nlp", "NLP", tags=[" NLP ", "nlp", "ЛИНГВИСТИКА", "PUBLIC"])
    assert page["tags"] == ["nlp", "public", "лингвистика"]
    renamed = wiki.patch("/api/pages/docs/nlp", auth=EDITOR, json={"path": "/docs/renamed"})
    assert renamed.status_code == 200
    assert renamed.json()["tags"] == page["tags"]
    assert paths(wiki.get("/api/pages", auth=EDITOR, params={"tag": "nlp"})) == ["/docs/renamed"]

    assert wiki.patch("/api/pages/docs/renamed", auth=EDITOR, json={"tags": ["bad,tag"]}).status_code == 422
    assert wiki.patch("/api/pages/docs/renamed", auth=EDITOR, json={"tags": []}).json()["tags"] == []
    assert wiki.get("/api/pages/docs/renamed", auth=READER).status_code == 403
    assert wiki.patch("/api/pages/docs/renamed", auth=EDITOR, json={"tags": ["temporary"]}).status_code == 200
    assert wiki.delete("/api/pages/docs/renamed", auth=EDITOR).status_code == 204
    assert paths(wiki.get("/api/pages", auth=EDITOR, params={"tag": "temporary"})) == []
    assert add_page(wiki, "/docs/renamed", "New")["tags"] == []


def test_tree_api_and_web_only_include_visible_pages_and_metadata(wiki):
    add_page(wiki, "/docs", "Закрытый заголовок", tags=["private-tag"])
    add_page(wiki, "/docs/nlp", "Открытый NLP", tags=["public", "nlp"])
    add_page(wiki, "/docs/private", "Закрытый сосед", tags=["nlp"])
    add_page(wiki, "/hidden/only", "Закрытая ветка")

    assert wiki.get("/api/tree").status_code == 401
    full = wiki.get("/api/tree", auth=EDITOR).json()
    assert full[0]["title"] == "Закрытый заголовок"
    assert full[0]["children"][1]["path"] == "/docs/private"
    assert full[1]["path"] == "/hidden"
    visible = wiki.get("/api/tree", auth=READER)
    assert visible.status_code == 200
    assert visible.json() == [
        {
            "segment": "docs", "path": "/docs", "title": None,
            "children": [{"segment": "nlp", "path": "/docs/nlp", "title": "Открытый NLP", "children": []}],
        }
    ]
    assert sign_in(wiki, "wiki-reader", "role-test-password").status_code == 303
    page = wiki.get("/", params={"q": "нет совпадения"})
    assert page.status_code == 200
    assert "Страницы не найдены" in page.text
    assert 'href="http://testserver/wiki/docs/nlp"' in page.text
    assert 'href="http://testserver/wiki/docs"' not in page.text
    for private in ["Закрытый заголовок", "Закрытый сосед", "/hidden", "private-tag"]:
        assert private not in page.text


def test_openapi_documents_search_and_tree(wiki):
    schema = wiki.get("/openapi.json").json()
    search = schema["paths"]["/api/pages"]["get"]
    assert {parameter["name"] for parameter in search["parameters"]} == {"q", "tag"}
    tree = schema["paths"]["/api/tree"]["get"]
    assert tree["security"] == [{"HTTPBasic": []}]
    assert "401" in tree["responses"]
    output = tree["responses"]["200"]["content"]["application/json"]
    assert output["schema"]["items"]["$ref"].endswith("/TreeNode")
    assert output["example"][0]["children"][0]["path"] == "/docs/nlp"


def test_tags_can_be_added_and_filtered_through_web(wiki):
    assert sign_in(wiki, "wiki-editor", "role-test-password").status_code == 303
    fields = {"csrf_token": csrf(wiki.get("/pages/new")), "path": "/docs/nlp", "title": "NLP"}
    draft = wiki.post("/pages/new", data=fields | {"tags": " NLP, лингвистика ", "is_public": "true"})
    assert draft.status_code == 200
    assert 'aria-label="Теги страницы"' in draft.text and "лингвистика" in draft.text
    assert wiki.get("/api/pages/docs/nlp", auth=READER).json()["tags"] == ["nlp", "public", "лингвистика"]
    edit = wiki.get("/pages/edit/docs/nlp")
    assert 'value="nlp, лингвистика"' in edit.text
    assert wiki.post("/pages/edit/docs/nlp", data=fields | {"tags": "syntax"}).status_code == 200
    filtered = wiki.get("/", params={"tag": "SYNTAX"})
    assert filtered.status_code == 200
    assert 'aria-label="Результаты поиска"' in filtered.text
    assert 'value="syntax" selected' in filtered.text
    assert wiki.get("/api/pages/docs/nlp", auth=READER).status_code == 403


def test_tree_supports_the_deepest_allowed_page_path(wiki):
    path = "/n" * 256
    add_page(wiki, path, "Deepest", tags=["public"])
    response = wiki.get("/api/tree", auth=READER)
    assert response.status_code == 200
    node = response.json()[0]
    while node["children"]:
        node = node["children"][0]
    assert node["path"] == path
    assert sign_in(wiki, "wiki-reader", "role-test-password").status_code == 303
    assert wiki.get("/").status_code == 200


def test_removing_public_hides_page_from_an_existing_reader_session(wiki):
    path = "/docs/nlp"
    add_page(wiki, path, "Доступ к странице", markdown="Проверка видимости", tags=["nlp", "public"])
    assert sign_in(wiki, "wiki-reader", "role-test-password").status_code == 303
    assert wiki.get("/wiki" + path).status_code == 200
    assert paths(wiki.get("/api/pages", auth=READER, params={"q": "видимости", "tag": "nlp"})) == [path]

    assert wiki.patch("/api/pages" + path, auth=EDITOR, json={"tags": ["nlp"]}).status_code == 200

    assert wiki.get("/wiki" + path).status_code == 403
    assert wiki.get("/api/pages" + path, auth=READER).status_code == 403
    for filters in ({"q": "видимости"}, {"tag": "nlp"}, {"q": "видимости", "tag": "nlp"}):
        assert paths(wiki.get("/api/pages", auth=READER, params=filters)) == []
        web = wiki.get("/", params=filters)
        assert web.status_code == 200
        assert path not in web.text and 'value="nlp"' not in web.text
    assert wiki.get("/api/tree", auth=READER).json() == []
