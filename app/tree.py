from collections.abc import Iterator

from pydantic import BaseModel, Field

from app.pages import PageSummary


class TreeNode(BaseModel):
    segment: str = Field(description="Один сегмент пути", examples=["docs"])
    path: str = Field(description="Полный путь узла", examples=["/docs"])
    title: str | None = Field(default=None, description="Заголовок доступной страницы; null для группы")
    children: list["TreeNode"] = Field(default_factory=list)


def build_tree(pages: list[PageSummary]) -> list[TreeNode]:
    roots: list[TreeNode] = []
    nodes: dict[str, TreeNode] = {}
    for page in pages:
        children = roots
        path = ""
        for segment in page.route.split("/"):
            path += "/" + segment
            node = nodes.get(path)
            if node is None:
                node = TreeNode(segment=segment, path=path)
                nodes[path] = node
                children.append(node)
            children = node.children
        node.title = page.title

    roots.sort(key=lambda node: node.segment)
    for node in nodes.values():
        node.children.sort(key=lambda child: child.segment)
    return roots


def tree_items(roots: list[TreeNode]) -> Iterator[TreeNode | None]:
    """Walk in display order; None marks the end of a child list."""
    pending: list[TreeNode | None] = list(reversed(roots))
    while pending:
        node = pending.pop()
        yield node
        if node is not None and node.children:
            pending.append(None)
            pending.extend(reversed(node.children))


def tree_records(roots: list[TreeNode]) -> list[dict]:
    # Pydantic's recursive serializer rejects some valid 512-character page paths.
    records: list[dict] = []
    levels = [records]
    for node in tree_items(roots):
        if node is None:
            levels.pop()
            continue
        record = node.model_dump(exclude={"children"})
        children: list[dict] = []
        record["children"] = children
        levels[-1].append(record)
        if node.children:
            levels.append(children)
    return records
