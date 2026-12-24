from typing import Any

from pydantic import BaseModel, Field


class QueryFilters(BaseModel):
    product_id: str | None = Field(
        None,
        description="Filter by specific product_id (scoped within the tenant)",
    )
    subject: str | None = Field(
        None,
        description="Filter by specific subject (e.g. 'billing', 'api-reference')",
    )
    document_ids: list[str] | None = Field(
        None,
        description="Restrict search to specific document IDs",
    )


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1, description="The search query text")
    top_k: int = Field(
        5, ge=1, le=50, description="Maximum number of relevant chunks to return"
    )
    min_confidence: float = Field(
        0.35,
        ge=0.0,
        le=1.0,
        description="Minimum confidence threshold for verbatim claims",
    )
    top_claims: int = Field(
        3, ge=1, le=20, description="Maximum number of verbatim claims to return"
    )
    filters: QueryFilters | None = Field(
        None,
        description="Optional metadata filters for narrowing the query",
    )


class ChunkResult(BaseModel):
    chunk_id: str = Field(..., description="Unique chunk identifier")
    document_id: str = Field(..., description="Source document identifier")
    score: float = Field(
        ...,
        description="Ranking score (cross-encoder rerank score when available, otherwise retrieval score)",
    )
    text: str = Field(..., description="Exact source-text slice for this chunk")
    start_char: int | None = Field(
        None, description="Inclusive start offset in canonical source text"
    )
    end_char: int | None = Field(
        None, description="Exclusive end offset in canonical source text"
    )
    source_sha256: str | None = Field(
        None, description="SHA-256 of the original uploaded document bytes"
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Associated chunk metadata (tenant_id, product_id, subject, page_number,"
            " filename, heading_path, etc.)"
        ),
    )


class VerbatimClaim(BaseModel):
    exact_claim: str = Field(
        ..., description="Verbatim claim sentence directly from the source document"
    )
    document_id: str = Field(..., description="Source document identifier")
    chunk_id: str | None = Field(None, description="Originating chunk identifier")
    filename: str = Field("", description="Source filename")
    confidence_score: float = Field(..., description="Relevance and grounding score")
    section_heading: str | None = Field(
        None, description="Immediate section heading of the claim"
    )
    heading_path: list[str] = Field(
        default_factory=list,
        description="Hierarchical heading breadcrumbs (e.g. ['Guide', 'Installation'])",
    )
    surrounding_context: str | None = Field(
        None, description="Context window surrounding the verbatim claim in the chunk"
    )
    start_char: int | None = Field(
        None, description="Inclusive start offset of the claim in canonical source text"
    )
    end_char: int | None = Field(
        None, description="Exclusive end offset of the claim in canonical source text"
    )
    source_sha256: str | None = Field(
        None, description="SHA-256 of the original uploaded document bytes"
    )


class QueryResponse(BaseModel):
    query: str = Field(..., description="The query string that was searched")
    tenant_id: str = Field(..., description="Tenant ID under which search was executed")
    claims: list[VerbatimClaim] = Field(
        default_factory=list,
        description=(
            "Verbatim claims extracted directly from documents answering the query"
            " without LLM alterations"
        ),
    )
    results: list[ChunkResult] = Field(
        default_factory=list, description="Ranked matching chunks"
    )
    total_results: int = Field(0, description="Total matching chunks returned")
    abstained: bool = Field(
        False, description="Whether the query was abstained due to low confidence"
    )
    confidence_score: float | None = Field(
        None, description="Max confidence score across candidates"
    )
