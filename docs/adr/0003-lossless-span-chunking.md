# ADR 0003: Span-Exact Chunking as Milestone 1 Blocker

## Status
Accepted (2026-10-27)

## Context
Standard character-splitting chunkers split text on arbitrary whitespace and `.strip()`-merge boundaries. This mutates the original text, rendering byte-exact substring verification (`assert claim in original_source`) impossible.

## Decision
1. Span-exact chunking is mandatory for Milestone 1.
2. Parsers must capture start and end character offsets (`start_char`, `end_char`) directly from the original document bytes before any normalization.
3. Chunker implementations must only choose boundary split points without modifying or re-spacing the source characters (`chunk.text == original[start_char:end_char]`).

## Consequences
- Every retrieved claim can be independently verified against original document content hashes.
- Eliminates downstream offset drift across chunking, embedding, and retrieval pipelines.
