from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field


class ParsedPage(BaseModel):
    page_number: int = Field(1, description="1-indexed page or section number")
    text: str = Field(..., description="Exact slice of canonical source text for this page/section")
    start_char: int = Field(0, ge=0, description="Inclusive start offset in canonical source text")
    end_char: int = Field(0, ge=0, description="Exclusive end offset in canonical source text")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional page-level metadata")


class BaseParser(ABC):
    @abstractmethod
    def parse(self, file_bytes: bytes, filename: str) -> list[ParsedPage]:
        """Extracts structured text from raw document bytes with source offsets."""

    def canonical_text(
        self,
        file_bytes: bytes,
        filename: str,
        pages: list[ParsedPage] | None = None,
    ) -> str:
        """Return the canonical text that page/chunk offsets are relative to.

        For multi-page formats using page-joined offsets this joins page text with
        the same newline separator the parser used to compute offsets.
        """
        if pages is not None:
            return "\n".join(page.text for page in pages)
        return ""
