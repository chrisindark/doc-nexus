import os

from app.services.parsers.base import BaseParser
from app.services.parsers.html import HTMLParser
from app.services.parsers.markdown import MarkdownParser
from app.services.parsers.pdf import PDFParser
from app.services.parsers.text import TextParser

_PARSER_REGISTRY: dict[str, type[BaseParser]] = {
    ".pdf": PDFParser,
    ".html": HTMLParser,
    ".htm": HTMLParser,
    ".md": MarkdownParser,
    ".markdown": MarkdownParser,
    ".txt": TextParser,
    ".text": TextParser,
    ".json": TextParser,
    ".csv": TextParser,
}


def get_parser_for_filename(filename: str, content_type: str = "") -> BaseParser:
    """Returns the appropriate parser based on file extension or MIME content type."""
    _, ext = os.path.splitext(filename.lower())
    if ext in _PARSER_REGISTRY:
        return _PARSER_REGISTRY[ext]()

    # Fallback to content-type matching
    if "pdf" in content_type:
        return PDFParser()
    if "html" in content_type:
        return HTMLParser()
    if "markdown" in content_type:
        return MarkdownParser()

    # Default fallback to plain text parser
    return TextParser()
