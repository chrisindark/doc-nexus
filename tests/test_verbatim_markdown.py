import io

import pytest
from httpx import ASGITransport, AsyncClient
from qdrant_client import QdrantClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.dependencies import (
    get_db_service,
    get_document_chunks_collection,
    get_embedding_service,
    get_reranker_service,
)
from app.db.database import Base, get_db
from app.main import create_app
from app.services.db_service import DatabaseService
from app.services.embeddings.sentence_transformer import (
    DeterministicMockEmbeddingService,
)
from app.services.inference_client import MockInferenceClient
from app.services.parsers.markdown import MarkdownParser
from app.services.qdrant import DocumentChunksCollection, QdrantClientService
from app.services.reranker import RerankerService


def test_markdown_parser_advanced_features():
    parser = MarkdownParser()
    raw_md = b"""---
author: test_team
category: docs
---
# Antigravity Manual

Welcome to the manual.

## Architecture
The system is built on a tri-store approach.

```python
# This comment should NOT trigger a section break
def connect():
    return True
```

### Storage Layer
The storage layer uses Qdrant for vectors and SQLite for metadata.
"""
    pages = parser.parse(raw_md, "manual.md")

    assert len(pages) == 3

    # Section 1: H1
    assert pages[0].metadata["section_heading"] == "Antigravity Manual"
    assert pages[0].metadata["heading_path"] == ["Antigravity Manual"]
    assert pages[0].metadata.get("frontmatter") == {"author": "test_team", "category": "docs"}
    assert "Welcome to the manual." in pages[0].text

    # Section 2: H2 (containing code block with comments)
    assert pages[1].metadata["section_heading"] == "Architecture"
    assert pages[1].metadata["heading_path"] == ["Antigravity Manual", "Architecture"]
    assert "def connect():" in pages[1].text
    assert "# This comment should NOT trigger a section break" in pages[1].text

    # Section 3: H3
    assert pages[2].metadata["section_heading"] == "Storage Layer"
    assert pages[2].metadata["heading_path"] == [
        "Antigravity Manual",
        "Architecture",
        "Storage Layer",
    ]
    assert "Qdrant for vectors" in pages[2].text


@pytest.fixture
async def test_app():
    test_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    test_session_local = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_db():
        async with test_session_local() as session:
            yield session

    mock_embedder = DeterministicMockEmbeddingService(dimension=64)
    mock_client_service = QdrantClientService(client=QdrantClient(":memory:"))
    mock_store = DocumentChunksCollection(
        client_service=mock_client_service,
        collection_name="test_verbatim_col",
        dimension=64,
    )

    test_db_service = DatabaseService(session_factory=test_session_local)

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_db_service] = lambda: test_db_service
    app.dependency_overrides[get_embedding_service] = lambda: mock_embedder
    app.dependency_overrides[get_document_chunks_collection] = lambda: mock_store
    app.dependency_overrides[get_reranker_service] = lambda: RerankerService(
        client=MockInferenceClient(dimension=64),
        confidence_threshold=0.1,
    )

    yield app

    app.dependency_overrides.clear()
    await test_engine.dispose()


@pytest.mark.asyncio
async def test_end_to_end_markdown_ingest_and_verbatim_claim_qa(test_app):
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Tenant Acme ingests refund policy markdown
        raw_doc_text = (
            "# Company Policies\n\n"
            "## Refund Guidelines\n"
            "Refund requests submitted within 30 days are processed automatically.\n"
            "Customers must provide a valid receipt to receive cash refunds.\n\n"
            "## Warranty Coverage\n"
            "All hardware includes a two year limited replacement warranty."
        )
        file_bytes = io.BytesIO(raw_doc_text.encode("utf-8"))

        res = await client.post(
            "/api/v1/ingest",
            headers={"X-Tenant-ID": "acme_corp"},
            files={"file": ("policies.md", file_bytes, "text/markdown")},
            data={"product_id": "billing_app", "subject": "policy"},
        )
        assert res.status_code == 202
        job_data = res.json()
        job_id = job_data["job_id"]
        document_id = job_data["document_id"]

        # 2. Check job completion
        status_res = await client.get(
            f"/api/v1/status/{job_id}", headers={"X-Tenant-ID": "acme_corp"}
        )
        assert status_res.status_code == 200
        assert status_res.json()["status"] == "completed"

        # 3. List documents API
        list_res = await client.get(
            "/api/v1/documents", headers={"X-Tenant-ID": "acme_corp"}
        )
        assert list_res.status_code == 200
        docs_list = list_res.json()
        assert docs_list["total"] == 1
        assert docs_list["documents"][0]["id"] == document_id
        assert docs_list["documents"][0]["filename"] == "policies.md"

        # 4. Cross-tenant document listing isolation:
        # Tenant Initech sees 0 documents
        other_list = await client.get(
            "/api/v1/documents", headers={"X-Tenant-ID": "initech_corp"}
        )
        assert other_list.status_code == 200
        assert other_list.json()["total"] == 0

        # 5. Query for refund policy and verify claims are 100% verbatim
        query_res = await client.post(
            "/api/v1/query",
            headers={"X-Tenant-ID": "acme_corp"},
            json={
                "query": "What is the policy for refund requests submitted within 30 days?",
                "top_k": 5,
                "min_confidence": 0.2,
            },
        )
        assert query_res.status_code == 200
        q_data = query_res.json()
        assert len(q_data["results"]) > 0

        # Verify claims
        claims = q_data["claims"]
        assert len(claims) > 0
        top_claim = claims[0]

        # Verify verbatim guarantee: exact substring in source document
        assert top_claim["exact_claim"] in raw_doc_text
        assert "Refund requests submitted within 30 days" in top_claim["exact_claim"]
        assert top_claim["document_id"] == document_id
        assert top_claim["filename"] == "policies.md"
        assert top_claim["section_heading"] == "Refund Guidelines"
        assert top_claim["heading_path"] == ["Company Policies", "Refund Guidelines"]

        # 6. Delete document API
        del_res = await client.delete(
            f"/api/v1/documents/{document_id}", headers={"X-Tenant-ID": "acme_corp"}
        )
        assert del_res.status_code == 204

        # Verify document is gone from list
        post_del_list = await client.get(
            "/api/v1/documents", headers={"X-Tenant-ID": "acme_corp"}
        )
        assert post_del_list.json()["total"] == 0

        # Verify query returns no results now
        empty_query = await client.post(
            "/api/v1/query",
            headers={"X-Tenant-ID": "acme_corp"},
            json={"query": "refund requests"},
        )
        assert len(empty_query.json()["results"]) == 0
        assert len(empty_query.json()["claims"]) == 0
