import io

from pypdf import PdfReader

from app.services.parsers.base import BaseParser, ParsedPage


class PDFParser(BaseParser):
    def parse(self, file_bytes: bytes, filename: str) -> list[ParsedPage]:
        pages: list[ParsedPage] = []
        try:
            reader = PdfReader(io.BytesIO(file_bytes))
            page_texts: list[tuple[int, str]] = []
            for idx, page in enumerate(reader.pages):
                extracted = page.extract_text() or ""
                text = extracted.strip()
                if text:
                    page_texts.append((idx + 1, text))

            offset = 0
            for page_number, text in page_texts:
                pages.append(
                    ParsedPage(
                        page_number=page_number,
                        text=text,
                        start_char=offset,
                        end_char=offset + len(text),
                        metadata={
                            "filename": filename,
                            "total_pages": len(reader.pages),
                        },
                    )
                )
                offset += len(text) + 1
        except Exception as e:
            raise ValueError(f"Failed to parse PDF file '{filename}': {e!s}") from e

        if not pages:
            pages.append(
                ParsedPage(
                    page_number=1,
                    text="",
                    start_char=0,
                    end_char=0,
                    metadata={"filename": filename, "warning": "empty_document"},
                )
            )
        return pages

    def canonical_text(
        self,
        file_bytes: bytes,
        filename: str,
        pages: list[ParsedPage] | None = None,
    ) -> str:
        if pages is not None:
            return "\n".join(page.text for page in pages)
        return "\n".join(page.text for page in self.parse(file_bytes, filename))
