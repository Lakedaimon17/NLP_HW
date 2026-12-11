import nh3
from markdown_it import MarkdownIt

_parser = MarkdownIt("commonmark", {"html": False})
_cleaner = nh3.Cleaner(
    tags={"a", "blockquote", "br", "code", "em", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "img", "li", "ol", "p", "pre", "strong", "ul"},
    attributes={"a": {"href", "title"}, "img": {"src", "alt", "title"}, "ol": {"start"}},
    url_schemes={"https", "http", "mailto"},
)


def render_markdown(source: str) -> str:
    return _cleaner.clean(_parser.render(source))
