import re
from bisect import bisect_right
from typing import Any

from app.services.parsers.base import BaseParser, ParsedPage


class MarkdownParser(BaseParser):
    """
    Enhanced Markdown parser that preserves structural document hierarchy:
    - Parses YAML frontmatter if present
    - Respects fenced code blocks (does not split inside ``` code blocks)
    - Builds hierarchical heading breadcrumbs (e.g. ['Architecture', 'Storage'])
    - Preserves exact section text with absolute character offsets into the source
    """

    def parse(self, file_bytes: bytes, filename: str) -> list[ParsedPage]:
        try:
            content = file_bytes.decode("utf-8", errors="replace")
            if not content.strip():
                return [
                    ParsedPage(
                        page_number=1,
                        text="",
                        start_char=0,
                        end_char=0,
                        metadata={"filename": filename, "heading_path": []},
                    )
                ]

            lines = content.splitlines(keepends=True)
            line_offsets: list[int] = []
            offset = 0
            for line in lines:
                line_offsets.append(offset)
                offset += len(line)

            def bare_line(idx: int) -> str:
                return lines[idx].rstrip("\r\n")

            def line_number_at(char_offset: int) -> int:
                return max(1, bisect_right(line_offsets, char_offset))

            # 1. Parse optional YAML frontmatter
            frontmatter: dict[str, Any] = {}
            start_line_idx = 0
            if lines and bare_line(0).strip() == "---":
                for idx in range(1, len(lines)):
                    if bare_line(idx).strip() == "---":
                        fm_text = "\n".join(bare_line(j) for j in range(1, idx))
                        frontmatter = self._parse_simple_yaml(fm_text)
                        start_line_idx = idx + 1
                        break

            # 2. Stateful line scan: partition into sections by heading (# through ######)
            # while ignoring headings inside code blocks. Sections are exact slices.
            sections: list[tuple[int, int, str | None, list[str]]] = []
            current_start = (
                line_offsets[start_line_idx]
                if start_line_idx < len(lines)
                else len(content)
            )
            current_heading_stack: list[tuple[int, str]] = []
            current_section_heading: str | None = None
            current_heading_path: list[str] = []

            in_code_block = False
            code_block_fence: str | None = None

            for line_idx in range(start_line_idx, len(lines)):
                line = bare_line(line_idx)
                stripped = line.strip()
                line_start = line_offsets[line_idx]

                if stripped.startswith(("```", "~~~")):
                    fence = stripped[:3]
                    if not in_code_block:
                        in_code_block = True
                        code_block_fence = fence
                    elif code_block_fence == fence:
                        in_code_block = False
                        code_block_fence = None

                heading_match = None
                if not in_code_block:
                    heading_match = re.match(r"^(#{1,6})\s+(.+?)\s*$", stripped)

                if heading_match:
                    if line_start > current_start:
                        section_text = content[current_start:line_start]
                        if section_text.strip():
                            sections.append(
                                (
                                    current_start,
                                    line_start,
                                    current_section_heading,
                                    list(current_heading_path),
                                )
                            )

                    level = len(heading_match.group(1))
                    title = heading_match.group(2).strip()
                    while current_heading_stack and current_heading_stack[-1][0] >= level:
                        current_heading_stack.pop()
                    current_heading_stack.append((level, title))

                    current_heading_path = [t for _, t in current_heading_stack]
                    current_section_heading = title
                    current_start = line_start

            if current_start < len(content):
                section_text = content[current_start:]
                if section_text.strip():
                    sections.append(
                        (
                            current_start,
                            len(content),
                            current_section_heading,
                            list(current_heading_path),
                        )
                    )

            if not sections:
                return [
                    ParsedPage(
                        page_number=1,
                        text="",
                        start_char=0,
                        end_char=0,
                        metadata={"filename": filename, "heading_path": []},
                    )
                ]

            pages: list[ParsedPage] = []
            for idx, (start_char, end_char, heading, path) in enumerate(sections):
                meta: dict[str, Any] = {
                    "filename": filename,
                    "heading_path": path,
                    "start_line": line_number_at(start_char),
                    "end_line": line_number_at(max(start_char, end_char - 1)),
                }
                if heading:
                    meta["section_heading"] = heading
                if frontmatter:
                    meta["frontmatter"] = frontmatter

                pages.append(
                    ParsedPage(
                        page_number=idx + 1,
                        text=content[start_char:end_char],
                        start_char=start_char,
                        end_char=end_char,
                        metadata=meta,
                    )
                )

            return pages
        except Exception as e:
            raise ValueError(f"Failed to parse Markdown file '{filename}': {e!s}") from e

    def canonical_text(
        self,
        file_bytes: bytes,
        filename: str,
        pages: list[ParsedPage] | None = None,
    ) -> str:
        return file_bytes.decode("utf-8", errors="replace")

    def _parse_simple_yaml(self, text: str) -> dict[str, Any]:
        """Simple key-value frontmatter parser without external yaml dependency."""
        result: dict[str, Any] = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" in line:
                k, v = line.split(":", 1)
                k = k.strip()
                v = v.strip().strip("\"'")
                result[k] = v
        return result
