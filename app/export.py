import sqlite3
from contextlib import ExitStack
from functools import partial
from tempfile import SpooledTemporaryFile
from typing import BinaryIO
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from app.pages import canonical_path, export_snapshot

ZIP_MEDIA_TYPE = "application/zip"
ZIP_DISPOSITION = 'attachment; filename="miniwiki.zip"'


class ZipDownload(StreamingResponse):
    media_type = ZIP_MEDIA_TYPE

    def __init__(self, archive: BinaryIO, size: int) -> None:
        self.archive = archive
        super().__init__(
            iter(partial(archive.read, 64 * 1024), b""),
            headers={"Content-Disposition": ZIP_DISPOSITION, "Content-Length": str(size)},
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.archive.close()


def _archive_directories(paths: list[str]) -> set[str]:
    directories: set[str] = set()
    for path in paths:
        if canonical_path(path) != path:
            raise ValueError("An export page path is not canonical")
        directory = path[1:].rpartition("/")[0]
        while directory and directory not in directories:
            directories.add(directory)
            directory = directory.rpartition("/")[0]
    return directories


def export_archive(db: sqlite3.Connection) -> ZipDownload:
    with ExitStack() as cleanup:
        archive = cleanup.enter_context(SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b"))
        with export_snapshot(db) as (paths, pages), ZipFile(archive, "w", ZIP_DEFLATED) as output:
            directories = _archive_directories(paths)
            for page in pages:
                stem = page["path"][1:]
                name = stem + ".md"
                if name in directories:
                    # The canonical path alphabet excludes '~', so this cannot shadow another page.
                    name = stem + "~page.md"
                output.writestr(name, page["markdown"].encode("utf-8"))

        size = archive.tell()
        archive.seek(0)
        response = ZipDownload(archive, size)
        cleanup.pop_all()  # The response closes the archive when streaming ends.
        return response
