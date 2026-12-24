from app.services.parsers.base import BaseParser, ParsedPage


class TextParser(BaseParser):
    def parse(self, file_bytes: bytes, filename: str) -> list[ParsedPage]:
        try:
            text = file_bytes.decode("utf-8", errors="replace")
            return [
                ParsedPage(
                    page_number=1,
                    text=text,
                    start_char=0,
                    end_char=len(text),
                    metadata={"filename": filename},
                )
            ]
        except Exception as e:
            raise ValueError(f"Failed to parse text file '{filename}': {e!s}") from e

    def canonical_text(
        self,
        file_bytes: bytes,
        filename: str,
        pages: list[ParsedPage] | None = None,
    ) -> str:
        return file_bytes.decode("utf-8", errors="replace")
