import uuid
from typing import Any

from pydantic import BaseModel, Field

from app.services.parsers.base import ParsedPage


class DocumentChunk(BaseModel):
    chunk_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    document_id: str
    tenant_id: str
    product_id: str
    subject: str | None = None
    filename: str
    text: str
    page_number: int = 1
    chunk_index: int = 0
    start_char: int = 0
    end_char: int = 0
    source_sha256: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RecursiveCharacterChunker:
    def __init__(
        self,
        chunk_size: int = 500,
        chunk_overlap: int = 100,
        separators: list[str] | None = None,
    ):
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        self.chunk_size = chunk_size
        self.chunk_overlap = max(0, min(chunk_overlap, chunk_size - 1))
        self.separators = separators or ["\n\n", "\n", ". ", "! ", "? ", "; ", " ", ""]

    def _find_boundary(self, text: str, start: int, hard_end: int) -> int:
        min_boundary = start + max(
            1, (hard_end - start) // 3, self.chunk_overlap + 1
        )
        for separator in self.separators:
            if not separator:
                continue
            pos = text.rfind(separator, start, hard_end)
            if pos != -1:
                boundary = pos + len(separator)
                if boundary > min_boundary:
                    return boundary
        return hard_end

    def _chunk_spans(self, text: str) -> list[tuple[int, int]]:
        """Return exact local [start, end) spans that never rewrite source text."""
        spans: list[tuple[int, int]] = []
        length = len(text)
        start = 0

        while start < length:
            while start < length and text[start].isspace():
                start += 1
            if start >= length:
                break

            hard_end = min(start + self.chunk_size, length)
            reaches_end = hard_end >= length
            end = (
                self._find_boundary(text, start, hard_end)
                if not reaches_end
                else length
            )
            while end > start and text[end - 1].isspace():
                end -= 1
            if end <= start:
                end = min(start + 1, length)

            spans.append((start, end))
            if reaches_end:
                break
            if end >= length:
                break

            next_start = max(start + 1, end - self.chunk_overlap)
            start = next_start

        return spans

    def chunk_document(
        self,
        pages: list[ParsedPage],
        document_id: str,
        tenant_id: str,
        product_id: str,
        filename: str,
        subject: str | None = None,
        custom_metadata: dict[str, Any] | None = None,
        source_sha256: str | None = None,
    ) -> list[DocumentChunk]:
        all_chunks: list[DocumentChunk] = []
        global_index = 0

        for page in pages:
            page_text = page.text
            if not page_text.strip():
                continue

            for local_start, local_end in self._chunk_spans(page_text):
                split_text = page_text[local_start:local_end]
                if not split_text:
                    continue

                chunk_meta = {
                    **(custom_metadata or {}),
                    **page.metadata,
                }

                chunk = DocumentChunk(
                    document_id=document_id,
                    tenant_id=tenant_id,
                    product_id=product_id,
                    subject=subject,
                    filename=filename,
                    text=split_text,
                    page_number=page.page_number,
                    chunk_index=global_index,
                    start_char=page.start_char + local_start,
                    end_char=page.start_char + local_end,
                    source_sha256=source_sha256,
                    metadata=chunk_meta,
                )
                all_chunks.append(chunk)
                global_index += 1

        return all_chunks
