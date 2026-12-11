from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ValidationError

from app.auth import (
    LOGIN_COOKIE,
    SESSION_COOKIE,
    SESSION_SECONDS,
    WebSession,
    authenticate,
    check_csrf,
    close_session,
    create_session,
    new_token,
    require_admin,
    require_read,
    require_write,
)
from app.db import Database
from app.export import ZipDownload, export_archive
from app.markdown import render_markdown
from app.pages import (
    Markdown,
    PageCreate,
    PagePatch,
    SearchQuery,
    TagFilter,
    create_page,
    delete_page,
    get_page,
    list_pages,
    route_path,
    update_page,
)
from app.tree import build_tree, tree_items

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).with_name("templates"))


class PageForm(BaseModel):
    path: str = ""
    title: str = ""
    markdown: str = ""
    is_public: bool = False
    tags: str = ""
    csrf_token: str = ""

    def page_data(self) -> PageCreate:
        tags = [tag for tag in self.tags.split(",") if tag.strip()]
        if self.is_public:
            tags.append("public")
        return PageCreate(
            path=self.path,
            title=self.title,
            markdown=self.markdown,
            tags=tags,
        )


def login_form(request: Request, *, rejected: bool = False) -> Response:
    token = new_token()
    response = templates.TemplateResponse(
        request, "login.html", {"csrf_token": token, "rejected": rejected}, status_code=401 if rejected else 200
    )
    response.set_cookie(
        LOGIN_COOKIE, token, max_age=600, httponly=True, samesite="lax", secure=request.url.scheme == "https"
    )
    return response


@router.get("/login", name="login")
def show_login(request: Request) -> Response:
    return login_form(request)


@router.post("/login")
def sign_in(
    request: Request,
    db: Database,
    username: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
) -> Response:
    check_csrf(request.cookies.get(LOGIN_COOKIE, ""), csrf_token)
    user = authenticate(db, username, password)
    if user is None:
        return login_form(request, rejected=True)

    token = create_session(db, user, previous_token=request.cookies.get(SESSION_COOKIE))
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    response.delete_cookie(LOGIN_COOKIE, httponly=True, samesite="lax", secure=request.url.scheme == "https")
    return response


@router.post("/logout", name="logout")
def sign_out(request: Request, db: Database, session: WebSession, csrf_token: Annotated[str, Form()]) -> Response:
    check_csrf(session.csrf_token, csrf_token)
    close_session(db, request.cookies.get(SESSION_COOKIE, ""))
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE, httponly=True, samesite="lax", secure=request.url.scheme == "https")
    return response


@router.get("/", name="home")
def home(
    request: Request,
    db: Database,
    session: WebSession,
    q: Annotated[SearchQuery, Query()] = "",
    tag: Annotated[TagFilter, Query()] = "",
) -> Response:
    public_only = session.user.public_only
    visible_pages = list_pages(db, public_only=public_only)
    pages = list_pages(db, public_only=public_only, query=q, tag=tag) if q or tag else visible_pages
    tags = sorted({name for page in visible_pages for name in page.tags})
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "session": session, "pages": pages, "tree": list(tree_items(build_tree(visible_pages))),
            "q": q, "tag": tag, "tags": tags,
        },
    )


@router.get("/wiki/{path:path}", name="view_page")
def view_page(request: Request, path: str, db: Database, session: WebSession) -> Response:
    page = get_page(db, route_path(path))
    require_read(session.user, is_public=page.is_public)
    return templates.TemplateResponse(
        request, "page.html", {"session": session, "page": page, "rendered_html": render_markdown(page.markdown)}
    )


@router.get("/export", name="export_pages")
def download_export(db: Database, session: WebSession) -> ZipDownload:
    require_admin(session.user)
    return export_archive(db)


def editor(
    request: Request,
    session: WebSession,
    form: PageForm,
    *,
    edit_path: str | None = None,
    error: str = "",
    status_code: int = 200,
) -> Response:
    action = (
        request.url_for("save_edit", path=edit_path[1:]) if edit_path is not None else request.url_for("save_new")
    )
    return templates.TemplateResponse(
        request,
        "editor.html",
        {"session": session, "form": form, "editing": edit_path is not None, "action": action, "error": error},
        status_code=status_code,
    )


@router.get("/pages/new", name="new_page")
def new_page(request: Request, session: WebSession) -> Response:
    require_write(session.user)
    return editor(request, session, PageForm())


@router.get("/pages/edit/{path:path}", name="edit_page")
def edit_page(request: Request, path: str, db: Database, session: WebSession) -> Response:
    require_write(session.user)
    page = get_page(db, route_path(path))
    form = PageForm(
        path=page.path,
        title=page.title,
        markdown=page.markdown,
        is_public=page.is_public,
        tags=", ".join(tag for tag in page.tags if tag != "public"),
    )
    return editor(request, session, form, edit_path=page.path)


def save_page(request: Request, db: Database, session: WebSession, form: PageForm, path: str | None) -> Response:
    require_write(session.user)
    check_csrf(session.csrf_token, form.csrf_token)
    try:
        data = form.page_data()
        page = create_page(db, data) if path is None else update_page(db, path, PagePatch(**data.model_dump()))
    except ValidationError as error:
        details = error.errors(include_input=False)
        labels = {"path": "Путь", "title": "Заголовок", "markdown": "Markdown", "tags": "Теги"}
        message = "; ".join(f"{labels[item['loc'][0]]}: {item['msg']}" for item in details)
        return editor(request, session, form, edit_path=path, error=message, status_code=422)
    except HTTPException as error:
        if error.status_code != 409:
            raise
        return editor(request, session, form, edit_path=path, error=error.detail, status_code=409)

    return RedirectResponse(request.url_for("view_page", path=page.route), status_code=303)


@router.post("/pages/new", name="save_new")
def save_new(request: Request, db: Database, session: WebSession, form: Annotated[PageForm, Form()]) -> Response:
    return save_page(request, db, session, form, None)


@router.post("/pages/edit/{path:path}", name="save_edit")
def save_edit(
    request: Request, path: str, db: Database, session: WebSession, form: Annotated[PageForm, Form()]
) -> Response:
    return save_page(request, db, session, form, route_path(path))


@router.post("/pages/delete/{path:path}", name="delete_page")
def remove_page(path: str, db: Database, session: WebSession, csrf_token: Annotated[str, Form()]) -> Response:
    require_write(session.user)
    check_csrf(session.csrf_token, csrf_token)
    delete_page(db, route_path(path))
    return RedirectResponse("/", status_code=303)


@router.post("/pages/preview", name="preview_page", response_class=HTMLResponse)
def preview_markdown(
    session: WebSession, csrf_token: Annotated[str, Form()], markdown: Annotated[Markdown, Form()] = ""
) -> HTMLResponse:
    require_write(session.user)
    check_csrf(session.csrf_token, csrf_token)
    return HTMLResponse(render_markdown(markdown))
