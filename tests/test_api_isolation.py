import io

import pytest
from httpx import ASGITransport, AsyncClient
from qdrant_client import QdrantClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.dependencies import (
    get_db_service,
    get_document_chunks_collection,
    get_embedding_service,
)
from app.db.database import Base, get_db
from app.main import create_app
from app.services.db_service import DatabaseService
from app.services.embeddings.sentence_transformer import (
    DeterministicMockEmbeddingService,
)
from app.services.qdrant import DocumentChunksCollection, QdrantClientService


@pytest.fixture
async def test_app():
    # In-memory SQLite for test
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

    # In-memory Qdrant and fast mock embeddings
    mock_embedder = DeterministicMockEmbeddingService(dimension=64)
    mock_client_service = QdrantClientService(client=QdrantClient(":memory:"))
    mock_store = DocumentChunksCollection(
        client_service=mock_client_service,
        collection_name="test_api_col",
        dimension=64,
    )

    test_db_service = DatabaseService(session_factory=test_session_local)

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_db_service] = lambda: test_db_service
    app.dependency_overrides[get_embedding_service] = lambda: mock_embedder
    app.dependency_overrides[get_document_chunks_collection] = lambda: mock_store

    yield app

    app.dependency_overrides.clear()
    await test_engine.dispose()


@pytest.mark.asyncio
async def test_missing_tenant_header(test_app):
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/v1/query", json={"query": "hello"})
        assert response.status_code == 400
        assert "X-Tenant-ID" in response.json()["detail"]


@pytest.mark.asyncio
async def test_end_to_end_ingest_and_multi_tenant_isolation(test_app):
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Tenant A ingests confidential doc
        file_a = io.BytesIO(
            b"# Project Alpha\nConfidential blueprint for Tenant A secret system."
        )
        res_a = await client.post(
            "/api/v1/ingest",
            headers={"X-Tenant-ID": "tenant_a"},
            files={"file": ("alpha_blueprint.md", file_a, "text/markdown")},
            data={"product_id": "prod_alpha", "subject": "blueprints"},
        )
        assert res_a.status_code == 202
        data_a = res_a.json()
        job_id_a = data_a["job_id"]
        assert data_a["tenant_id"] == "tenant_a"
        assert data_a["product_id"] == "prod_alpha"

        # 2. Tenant B ingests confidential doc
        file_b = io.BytesIO(
            b"# Project Beta\nClassified specification for Tenant B secret rocket."
        )
        res_b = await client.post(
            "/api/v1/ingest",
            headers={"X-Tenant-ID": "tenant_b"},
            files={"file": ("beta_specs.md", file_b, "text/markdown")},
            data={"product_id": "prod_beta", "subject": "rockets"},
        )
        assert res_b.status_code == 202
        data_b = res_b.json()
        job_id_b = data_b["job_id"]
        assert job_id_b is not None

        # 3. Check Job Status for Tenant A
        status_res_a = await client.get(
            f"/api/v1/status/{job_id_a}", headers={"X-Tenant-ID": "tenant_a"}
        )
        assert status_res_a.status_code == 200
        assert status_res_a.json()["status"] in ["completed", "processing", "pending"]

        # 4. Cross-tenant job status isolation:
        # Tenant B should NOT be able to inspect Tenant A's job
        forbidden_status = await client.get(
            f"/api/v1/status/{job_id_a}", headers={"X-Tenant-ID": "tenant_b"}
        )
        assert forbidden_status.status_code == 404

        # 5. Query as Tenant A:
        # Should find Project Alpha, NEVER Project Beta
        query_res_a = await client.post(
            "/api/v1/query",
            headers={"X-Tenant-ID": "tenant_a"},
            json={"query": "What are the confidential specifications?", "top_k": 10},
        )
        assert query_res_a.status_code == 200
        results_a = query_res_a.json()["results"]
        assert len(results_a) > 0
        for chunk in results_a:
            assert chunk["metadata"]["tenant_id"] == "tenant_a"
            assert "Tenant B" not in chunk["text"]

        # 6. Query as Tenant B:
        # Should find Project Beta, NEVER Project Alpha
        query_res_b = await client.post(
            "/api/v1/query",
            headers={"X-Tenant-ID": "tenant_b"},
            json={"query": "What are the confidential specifications?", "top_k": 10},
        )
        assert query_res_b.status_code == 200
        results_b = query_res_b.json()["results"]
        assert len(results_b) > 0
        for chunk in results_b:
            assert chunk["metadata"]["tenant_id"] == "tenant_b"
            assert "Tenant A" not in chunk["text"]

        # 7. Query with subject filter:
        # Filter for non-matching subject returns 0 chunks
        filtered_query = await client.post(
            "/api/v1/query",
            headers={"X-Tenant-ID": "tenant_a"},
            json={"query": "blueprint", "filters": {"subject": "non_existent_subject"}},
        )
        assert filtered_query.status_code == 200
        assert len(filtered_query.json()["results"]) == 0
