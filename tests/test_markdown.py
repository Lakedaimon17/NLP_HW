from conftest import csrf, sign_in

from app.markdown import render_markdown

SOURCE = '**Слово**\n\n<span data-note="example">Образец HTML</span>\n\n[Ссылка](https://example.test)'


def test_render_preserves_markdown_and_does_not_activate_raw_html():
    output = render_markdown(SOURCE)
    assert "<strong>Слово</strong>" in output
    assert "<span" not in output
    assert "&lt;span" in output
    assert 'href="https://example.test"' in output
    assert 'rel="noopener noreferrer"' in output


def test_saved_page_and_both_preview_endpoints_use_the_same_clean_html(wiki):
    assert sign_in(wiki, "wiki-editor", "role-test-password").status_code == 303
    api_auth = ("wiki-editor", "role-test-password")
    payload = {"path": "/docs/nlp", "title": "Markdown", "markdown": SOURCE}
    expected = render_markdown(SOURCE)
    preview = wiki.post("/api/markdown/preview", auth=api_auth, json={"markdown": SOURCE})
    assert preview.status_code == 200 and preview.json()["html"] == expected
    web_preview = wiki.post("/pages/preview", data={"markdown": SOURCE, "csrf_token": csrf(wiki.get("/pages/new"))})
    assert web_preview.status_code == 200 and web_preview.text == expected
    assert wiki.get("/api/pages/docs/nlp", auth=api_auth).status_code == 404

    assert wiki.post("/api/pages", auth=api_auth, json=payload).status_code == 201
    viewed = wiki.get("/api/pages/docs/nlp", auth=api_auth).json()
    assert viewed["markdown"] == SOURCE
    assert viewed["html"] == expected
    assert expected in wiki.get("/wiki/docs/nlp").text
    assert "<span data-note" not in wiki.get("/pages/edit/docs/nlp").text
