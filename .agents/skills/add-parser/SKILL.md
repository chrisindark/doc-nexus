---
name: add-parser
description: Guide for adding new document format parsers to the registry while preserving character offset integrity and metadata.
---

# Adding Document Parsers

Doc-nexus uses a registry-based parser factory to transform incoming document formats into structured `ParsedDocument` instances with metadata and page/block structure.

## 1. Parser Architecture
- Base interface: `app/services/parsers/base.py` (`BaseParser`, `ParsedDocument`, `ParsedPage`).
- Registry factory: `app/services/parsers/factory.py` (`_PARSER_REGISTRY`, `get_parser`).
- Implemented formats: `PDFParser` (`.pdf`), `HTMLParser` (`.html`), `MarkdownParser` (`.md`), `PlainTextParser` (`.txt`).

## 2. Implementation Steps
1. **Create Parser Module**:
   - Location: `app/services/parsers/<format>.py`.
   - Inherit from `BaseParser`.
   - Implement `parse(self, content: bytes, filename: Optional[str] = None) -> ParsedDocument`.
2. **Preserve Span & Metadata Integrity**:
   - For verbatim claim extraction, preserve character offsets or structure where applicable.
   - Extract title, section headings, or document structure into `metadata`.
3. **Register in Factory**:
   - Add entry in `_PARSER_REGISTRY` in `app/services/parsers/factory.py`:
     ```python
     _PARSER_REGISTRY: dict[str, type[BaseParser]] = {
         ".pdf": PDFParser,
         ".html": HTMLParser,
         ".md": MarkdownParser,
         ".txt": PlainTextParser,
         ".newext": NewFormatParser,
     }
     ```

## 3. Verification
Add unit tests in `tests/test_parsers.py`:
```bash
poetry run pytest tests/test_parsers.py -v
```
