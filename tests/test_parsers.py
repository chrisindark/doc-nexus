from app.services.parsers.factory import get_parser_for_filename
from app.services.parsers.html import HTMLParser
from app.services.parsers.markdown import MarkdownParser
from app.services.parsers.text import TextParser


def test_text_parser():
    parser = TextParser()
    content = b"This is a simple plain text document for testing."
    pages = parser.parse(content, "sample.txt")
    assert len(pages) == 1
    assert pages[0].page_number == 1
    assert "plain text document" in pages[0].text
    assert pages[0].metadata["filename"] == "sample.txt"


def test_html_parser():
    parser = HTMLParser()
    html_doc = b"""
    <!DOCTYPE html>
    <html>
      <head><title>Documentation Page</title></head>
      <body>
        <script>console.log("ignore script");</script>
        <style>body { color: red; }</style>
        <nav><a href="/">Home</a></nav>
        <h1>API Documentation</h1>
        <p>This is the main content of the doc.</p>
        <footer>Footer to ignore</footer>
      </body>
    </html>
    """
    pages = parser.parse(html_doc, "doc.html")
    assert len(pages) == 1
    assert "ignore script" not in pages[0].text
    assert "Footer to ignore" not in pages[0].text
    assert "API Documentation" in pages[0].text
    assert "main content of the doc" in pages[0].text
    assert pages[0].metadata.get("title") == "Documentation Page"


def test_markdown_parser():
    parser = MarkdownParser()
    md_doc = b"""# Introduction
This is the intro section.

## Installation
Run pip install mypkg to install the package.
"""
    pages = parser.parse(md_doc, "guide.md")
    assert len(pages) == 2
    assert "Introduction" in pages[0].text
    assert "Installation" in pages[1].text
    assert pages[0].metadata.get("section_heading") == "Introduction"
    assert pages[1].metadata.get("section_heading") == "Installation"


def test_parser_factory():
    assert isinstance(get_parser_for_filename("file.txt"), TextParser)
    assert isinstance(get_parser_for_filename("index.html"), HTMLParser)
    assert isinstance(get_parser_for_filename("README.md"), MarkdownParser)
    assert get_parser_for_filename("unknown.xyz").__class__ == TextParser
