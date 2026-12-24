from bs4 import BeautifulSoup

from app.services.parsers.base import BaseParser, ParsedPage


class HTMLParser(BaseParser):
    @staticmethod
    def _extract_text(file_bytes: bytes) -> tuple[str, str | None]:
        html_content = file_bytes.decode("utf-8", errors="replace")
        soup = BeautifulSoup(html_content, "html.parser")

        # Remove non-content elements
        for element in soup(
            ["script", "style", "noscript", "svg", "header", "footer", "nav"]
        ):
            element.decompose()

        title = (
            soup.title.string.strip()
            if soup.title and soup.title.string
            else None
        )
        text = soup.get_text(separator="\n", strip=True)
        return text, title

    def parse(self, file_bytes: bytes, filename: str) -> list[ParsedPage]:
        try:
            text, title = self._extract_text(file_bytes)
            metadata = {"filename": filename}
            if title:
                metadata["title"] = title

            return [
                ParsedPage(
                    page_number=1,
                    text=text,
                    start_char=0,
                    end_char=len(text),
                    metadata=metadata,
                )
            ]
        except Exception as e:
            raise ValueError(f"Failed to parse HTML file '{filename}': {e!s}") from e

    def canonical_text(
        self,
        file_bytes: bytes,
        filename: str,
        pages: list[ParsedPage] | None = None,
    ) -> str:
        if pages is not None:
            return "\n".join(page.text for page in pages)
        return self._extract_text(file_bytes)[0]
