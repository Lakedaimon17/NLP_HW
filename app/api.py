from typing import Annotated

from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.auth import ApiUser, require_admin, require_read, require_write
from app.db import Database
from app.export import ZIP_DISPOSITION, ZIP_MEDIA_TYPE, ZipDownload, export_archive
from app.markdown import render_markdown
from app.pages import (
    ApiPagePath,
    Markdown,
    Page,
    PageCreate,
    PagePatch,
    PageSummary,
    SearchQuery,
    TagFilter,
    create_page,
    delete_page,
    get_page,
    list_pages,
    update_page,
)
from app.tree import TreeNode, build_tree, tree_records

router = APIRouter(
    prefix="/api",
    tags=["Страницы"],
    responses={401: {"description": "Требуется аутентификация"}, 403: {"description": "Недостаточно прав"}},
)
NOT_FOUND = {"description": "Страница не найдена"}
CONFLICT = {"description": "Путь уже занят"}


class PageListItem(BaseModel):
    path: str
    title: str
    tags: tuple[str, ...]

    @classmethod
    def from_page(cls, page: PageSummary) -> "PageListItem":
        return cls(path=page.path, title=page.title, tags=page.tags)


class PageResponse(PageListItem):
    markdown: str
    html: str


class PreviewRequest(BaseModel):
    markdown: Markdown = Field(examples=["**Черновик**"])


class PreviewResponse(BaseModel):
    html: str


def page_response(page: Page) -> PageResponse:
    return PageResponse(
        path=page.path,
        title=page.title,
        markdown=page.markdown,
        tags=page.tags,
        html=render_markdown(page.markdown),
    )


@router.get("/pages", summary="Поиск и фильтрация доступных страниц")
def search(
    db: Database,
    user: ApiUser,
    q: Annotated[SearchQuery, Query(description="Подстрока в заголовке или Markdown", examples=["морфология"])] = "",
    tag: Annotated[TagFilter, Query(description="Точное имя тега без учёта регистра", examples=["nlp"])] = "",
) -> list[PageListItem]:
    """Подстрока и тег применяются вместе. Читателю доступны только страницы с тегом `public`."""
    return [PageListItem.from_page(page) for page in list_pages(db, public_only=user.public_only, query=q, tag=tag)]


@router.get(
    "/tree",
    summary="Дерево доступных страниц",
    response_model=list[TreeNode],
    responses={
        200: {
            "content": {
                "application/json": {
                    "example": [
                        {
                            "segment": "docs",
                            "path": "/docs",
                            "title": None,
                            "children": [{"segment": "nlp", "path": "/docs/nlp", "title": "NLP", "children": []}],
                        }
                    ]
                }
            }
        }
    },
)
def tree(db: Database, user: ApiUser) -> JSONResponse:
    """Строит иерархию только по доступным путям. Группа без доступной страницы имеет `title: null`."""
    roots = build_tree(list_pages(db, public_only=user.public_only))
    return JSONResponse(tree_records(roots))


@router.get(
    "/export",
    summary="Скачать ZIP всех страниц",
    status_code=200,
    response_class=ZipDownload,
    responses={
        200: {
            "description": "ZIP с исходным Markdown открытых и закрытых страниц",
            "content": {ZIP_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}},
            "headers": {"Content-Disposition": {"schema": {"type": "string", "example": ZIP_DISPOSITION}}},
        },
        403: {"description": "Экспорт доступен только администратору"},
    },
)
def download_export(db: Database, user: ApiUser) -> ZipDownload:
    """Только для `admin`. Сохраняет пути: `/docs/nlp` → `docs/nlp.md`."""
    require_admin(user)
    return export_archive(db)


@router.post("/pages", status_code=201, responses={409: CONFLICT}, summary="Создать страницу")
def create(data: PageCreate, db: Database, user: ApiUser) -> PageResponse:
    require_write(user)
    return page_response(create_page(db, data))


@router.get("/pages/{path:path}", responses={404: NOT_FOUND}, summary="Прочитать страницу")
def read(path: ApiPagePath, db: Database, user: ApiUser) -> PageResponse:
    """Вложенный путь передаётся без начального `/`, например `docs/nlp`."""
    page = get_page(db, path)
    require_read(user, is_public=page.is_public)
    return page_response(page)


@router.patch("/pages/{path:path}", responses={404: NOT_FOUND, 409: CONFLICT}, summary="Обновить страницу")
def update(path: ApiPagePath, data: PagePatch, db: Database, user: ApiUser) -> PageResponse:
    """Меняются указанные ненулевые поля. `tags` заменяет список целиком; `tags: []` очищает его."""
    require_write(user)
    return page_response(update_page(db, path, data))


@router.delete("/pages/{path:path}", status_code=204, responses={404: NOT_FOUND}, summary="Удалить страницу")
def delete(path: ApiPagePath, db: Database, user: ApiUser) -> Response:
    require_write(user)
    delete_page(db, path)
    return Response(status_code=204)


@router.post("/markdown/preview", summary="Предпросмотр Markdown без сохранения")
def preview(data: PreviewRequest, user: ApiUser) -> PreviewResponse:
    require_write(user)
    return PreviewResponse(html=render_markdown(data.markdown))
