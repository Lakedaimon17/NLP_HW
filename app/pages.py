import re
import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from typing import Annotated, NoReturn

from fastapi import HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.db import fold_text


def canonical_path(path: str) -> str:
    path = unicodedata.normalize("NFC", path)
    if not path.startswith("/") or len(path) > 512:
        raise ValueError("Укажите путь с начальным /, например /docs/nlp")

    segments = path[1:].split("/")
    if any(segment in {".", ".."} or not re.fullmatch(r"[\w.-]+", segment) for segment in segments):
        raise ValueError("Путь должен состоять из непустых сегментов с буквами, цифрами, '.', '-' или '_'")

    return path


def route_path(path: str) -> str:
    try:
        return canonical_path("/" + path)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def canonical_tag(value: str) -> str:
    tag = fold_text(value.strip())
    if not tag or len(tag) > 64 or "," in tag or any(unicodedata.category(char).startswith("C") for char in tag):
        raise ValueError("Тег должен содержать от 1 до 64 символов без запятых и управляющих символов")
    return tag


def normalize_tags(tags: list[str]) -> list[str]:
    return sorted(set(tags))


def normalize_tag_filter(value: str) -> str:
    return canonical_tag(value) if value.strip() else ""


PagePath = Annotated[str, AfterValidator(canonical_path)]
ApiPagePath = Annotated[str, AfterValidator(lambda path: canonical_path("/" + path))]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Markdown = Annotated[str, StringConstraints(max_length=100_000)]
Tag = Annotated[str, AfterValidator(canonical_tag)]
Tags = Annotated[list[Tag], AfterValidator(normalize_tags)]
SearchQuery = Annotated[str, StringConstraints(strip_whitespace=True, max_length=256)]
TagFilter = Annotated[str, AfterValidator(normalize_tag_filter)]


class PageCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"path": "/docs/nlp", "title": "NLP", "markdown": "**Текст страницы**", "tags": ["nlp", "public"]}
            ]
        },
    )

    path: PagePath
    title: Title
    markdown: Markdown = ""
    tags: Tags = Field(default_factory=list)


class PagePatch(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{"markdown": "**Новый текст**"}]})

    path: PagePath | None = None
    title: Title | None = None
    markdown: Markdown | None = None
    tags: Tags | None = None


@dataclass(frozen=True)
class PageSummary:
    path: str
    title: str
    tags: tuple[str, ...]

    @property
    def route(self) -> str:
        return self.path[1:]


@dataclass(frozen=True)
class Page(PageSummary):
    markdown: str

    @property
    def is_public(self) -> bool:
        return "public" in self.tags


def _read_tags(value: str | None) -> tuple[str, ...]:
    return tuple(sorted(value.split(","))) if value else ()


def get_page(db: sqlite3.Connection, path: str) -> Page:
    row = db.execute(
        """
        SELECT path, title, markdown,
               (SELECT group_concat(tag) FROM page_tags WHERE page_path = pages.path) AS tags
        FROM pages WHERE path = ?
        """,
        (path,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Страница не найдена")
    return Page(row["path"], row["title"], _read_tags(row["tags"]), row["markdown"])


def list_pages(
    db: sqlite3.Connection, *, public_only: bool, query: str = "", tag: str = ""
) -> list[PageSummary]:
    rows = db.execute(
        """
        SELECT path, title, (SELECT group_concat(tag) FROM page_tags WHERE page_path = pages.path) AS tags
        FROM pages
        WHERE (NOT :public_only OR EXISTS (
            SELECT 1 FROM page_tags WHERE page_path = pages.path AND tag = 'public'
        )) AND (:tag = '' OR EXISTS (
            SELECT 1 FROM page_tags WHERE page_path = pages.path AND tag = :tag
        )) AND (:query = '' OR instr(fold_text(title), :query) > 0 OR instr(fold_text(markdown), :query) > 0)
        ORDER BY path
        """,
        {"public_only": public_only, "tag": tag, "query": fold_text(query)},
    )
    return [PageSummary(row["path"], row["title"], _read_tags(row["tags"])) for row in rows]


@contextmanager
def export_snapshot(db: sqlite3.Connection) -> Iterator[tuple[list[str], sqlite3.Cursor]]:
    with db:
        # Both reads must see the same version of the page paths.
        db.execute("BEGIN")
        paths = [row["path"] for row in db.execute("SELECT path FROM pages")]
        with closing(db.execute("SELECT path, markdown FROM pages ORDER BY path")) as pages:
            yield paths, pages


def conflict_if_duplicate(error: sqlite3.IntegrityError) -> NoReturn:
    if error.sqlite_errorcode in (sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY, sqlite3.SQLITE_CONSTRAINT_UNIQUE):
        raise HTTPException(status_code=409, detail="Страница с таким путём уже существует") from error
    raise error


def _replace_tags(db: sqlite3.Connection, path: str, tags: list[str]) -> None:
    db.execute("DELETE FROM page_tags WHERE page_path = ?", (path,))
    db.executemany("INSERT INTO page_tags (page_path, tag) VALUES (?, ?)", ((path, tag) for tag in tags))


def create_page(db: sqlite3.Connection, page: PageCreate) -> Page:
    try:
        with db:
            db.execute(
                "INSERT INTO pages (path, title, markdown) VALUES (?, ?, ?)",
                (page.path, page.title, page.markdown),
            )
            db.executemany("INSERT INTO page_tags (page_path, tag) VALUES (?, ?)", ((page.path, tag) for tag in page.tags))
    except sqlite3.IntegrityError as error:
        conflict_if_duplicate(error)
    return Page(page.path, page.title, tuple(page.tags), page.markdown)


def update_page(db: sqlite3.Connection, path: str, changes: PagePatch) -> Page:
    try:
        with db:
            row = db.execute(
                """
                UPDATE pages SET path = COALESCE(?, path), title = COALESCE(?, title),
                    markdown = COALESCE(?, markdown)
                WHERE path = ? RETURNING path
                """,
                (changes.path, changes.title, changes.markdown, path),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Страница не найдена")
            if changes.tags is not None:
                _replace_tags(db, row["path"], changes.tags)
            return get_page(db, row["path"])
    except sqlite3.IntegrityError as error:
        conflict_if_duplicate(error)


def delete_page(db: sqlite3.Connection, path: str) -> None:
    with db:
        result = db.execute("DELETE FROM pages WHERE path = ?", (path,))
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Страница не найдена")
