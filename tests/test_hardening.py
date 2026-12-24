import hashlib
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
from app.core.validation import (
    ensure_within_root,
    sanitize_filename,
    validate_path_segment,
)
from app.db.database import Base, get_db
from app.main import create_app
from app.services import ingest_service as ingest_service_module
from app.services.chunker import RecursiveCharacterChunker
from app.services.db_service import DatabaseService
from app.services.embeddings.inference_embedding import (
    DeterministicMockDualEmbeddingService,
)
from app.services.inference_client import InferenceClient, MockInferenceClient
from app.services.parsers.base import ParsedPage
from app.services.parsers.markdown import MarkdownParser
from app.services.qdrant import DocumentChunksCollection, QdrantClientService
from app.services.reranker import RerankerService


@pytest.fixture
async def isolated_app(tmp_path, monkeypatch):
    monkeypatch.setattr(
        ingest_service_module.settings, "STORAGE_DIR", str(tmp_path / "uploads")
    )
    monkeypatch.setattr(ingest_service_module.settings, "MAX_UPLOAD_SIZE_BYTES", 1024 * 1024)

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

    mock_embedder = DeterministicMockDualEmbeddingService(dimension=64)
    mock_client_service = QdrantClientService(client=QdrantClient(":memory:"))
    mock_store = DocumentChunksCollection(
        client_service=mock_client_service,
        collection_name="test_hardening_col",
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


def test_markdown_parser_preserves_absolute_offsets():
    raw = (
        "---\r\n"
        "author: team\r\n"
        "---\r\n"
        "# Title\r\n"
        "\r\n"
        "First paragraph.\r\n"
        "## Child\r\n"
        "Second   paragraph.\r\n"
    )
    pages = MarkdownParser().parse(raw.encode("utf-8"), "doc.md")
    assert len(pages) == 2
    for page in pages:
        assert page.text == raw[page.start_char:page.end_char]
    assert pages[0].metadata["heading_path"] == ["Title"]
    assert pages[1].metadata["heading_path"] == ["Title", "Child"]


def test_chunker_emits_exact_source_spans_with_overlap():
    raw = "Alpha beta gamma. " + "Delta epsilon zeta   eta. " * 12
    parsed = [ParsedPage(page_number=1, text=raw, start_char=0, end_char=len(raw))]
    chunks = RecursiveCharacterChunker(chunk_size=80, chunk_overlap=30).chunk_document(
        pages=parsed,
        document_id="doc",
        tenant_id="tenant",
        product_id="prod",
        filename="doc.txt",
        source_sha256="abc",
    )
    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.text == raw[chunk.start_char:chunk.end_char]
        assert chunk.source_sha256 == "abc"


def test_validation_helpers_reject_path_traversal(tmp_path):
    with pytest.raises(ValueError):
        validate_path_segment("../escaped", "tenant")
    with pytest.raises(ValueError):
        validate_path_segment("a/b", "tenant")
    assert sanitize_filename("../../evil.txt") == "evil.txt"
    with pytest.raises(ValueError):
        ensure_within_root(tmp_path / ".." / "outside.txt", tmp_path)


def test_inference_client_prefers_raw_rerank_score():
    body = {"results": [{"index": 0, "score": 0.99, "score_raw": -2.5}]}
    assert InferenceClient._extract_rerank_scores(body, expected=1) == [-2.5]


@pytest.mark.asyncio
async def test_api_span_verification_and_claim_offsets(isolated_app):
    transport = ASGITransport(app=isolated_app)
    raw_text = (
        "# Policies\n\n"
        "## Refunds\n"
        "Refund requests submitted within 30 days are processed automatically.\n"
        "Receipts are required for cash refunds.\n"
    )
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post(
            "/api/v1/ingest",
            headers={"X-Tenant-ID": "tenant_a"},
            files={"file": ("policies.md", io.BytesIO(raw_text.encode()), "text/markdown")},
            data={"product_id": "prod_a", "subject": "policy"},
        )
        assert res.status_code == 202
        document_id = res.json()["document_id"]

        query_res = await client.post(
            "/api/v1/query",
            headers={"X-Tenant-ID": "tenant_a"},
            json={
                "query": "What is the refund policy?",
                "min_confidence": 0.1,
                "top_claims": 5,
            },
        )
        assert query_res.status_code == 200
        data = query_res.json()
        assert data["claims"]
        claim = data["claims"][0]
        assert claim["start_char"] is not None and claim["end_char"] is not None
        assert raw_text[claim["start_char"]:claim["end_char"]] == claim["exact_claim"]
        assert claim["source_sha256"] == hashlib.sha256(raw_text.encode()).hexdigest()

        expected_hash = hashlib.sha256(claim["exact_claim"].encode()).hexdigest()
        span_res = await client.get(
            f"/api/v1/documents/{document_id}/span",
            headers={"X-Tenant-ID": "tenant_a"},
            params={
                "start": claim["start_char"],
                "end": claim["end_char"],
                "expected_sha256": expected_hash,
            },
        )
        assert span_res.status_code == 200
        span = span_res.json()
        assert span["text"] == claim["exact_claim"]
        assert span["verified"] is True
        assert span["span_sha256"] == expected_hash

        wrong_hash_res = await client.get(
            f"/api/v1/documents/{document_id}/span",
            headers={"X-Tenant-ID": "tenant_a"},
            params={"start": 0, "end": 5, "expected_sha256": "0" * 64},
        )
        assert wrong_hash_res.json()["verified"] is False

        other_tenant = await client.get(
            f"/api/v1/documents/{document_id}/span",
            headers={"X-Tenant-ID": "tenant_b"},
            params={"start": 0, "end": 5},
        )
        assert other_tenant.status_code == 404

        bad_range = await client.get(
            f"/api/v1/documents/{document_id}/span",
            headers={"X-Tenant-ID": "tenant_a"},
            params={"start": 10, "end": 5},
        )
        assert bad_range.status_code == 400


@pytest.mark.asyncio
async def test_api_rejects_traversal_and_enforces_upload_limit(isolated_app, monkeypatch, tmp_path):
    transport = ASGITransport(app=isolated_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        bad_tenant = await client.post(
            "/api/v1/ingest",
            headers={"X-Tenant-ID": "../evil"},
            files={"file": ("test.txt", io.BytesIO(b"hello"), "text/plain")},
            data={"product_id": "prod_a"},
        )
        assert bad_tenant.status_code == 400

        bad_product = await client.post(
            "/api/v1/ingest",
            headers={"X-Tenant-ID": "tenant_a"},
            files={"file": ("test.txt", io.BytesIO(b"hello"), "text/plain")},
            data={"product_id": "../../evil"},
        )
        assert bad_product.status_code == 400

        traversal_filename = await client.post(
            "/api/v1/ingest",
            headers={"X-Tenant-ID": "tenant_a"},
            files={"file": ("../../evil.txt", io.BytesIO(b"sale content"), "text/plain")},
            data={"product_id": "prod_a"},
        )
        assert traversal_filename.status_code == 202
        assert traversal_filename.json()["filename"] == "evil.txt"
        stored_files = [p for p in (tmp_path / "uploads").rglob("*") if p.is_file()]
        assert len(stored_files) == 1
        assert stored_files[0].name.endswith("_evil.txt")

        monkeypatch.setattr(ingest_service_module.settings, "MAX_UPLOAD_SIZE_BYTES", 10)
        oversized = await client.post(
            "/api/v1/ingest",
            headers={"X-Tenant-ID": "tenant_a"},
            files={"file": ("big.txt", io.BytesIO(b"x" * 11), "text/plain")},
            data={"product_id": "prod_a"},
        )
        assert oversized.status_code == 413


@pytest.mark.asyncio
async def test_ingestion_deduplicates_identical_content(isolated_app):
    transport = ASGITransport(app=isolated_app)
    content = b"# Dedup\nIdentical content should not be indexed twice.\n"
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        first = await client.post(
            "/api/v1/ingest",
            headers={"X-Tenant-ID": "tenant_a"},
            files={"file": ("one.md", io.BytesIO(content), "text/markdown")},
            data={"product_id": "prod_a", "subject": "policy"},
        )
        second = await client.post(
            "/api/v1/ingest",
            headers={"X-Tenant-ID": "tenant_a"},
            files={"file": ("two.md", io.BytesIO(content), "text/markdown")},
            data={"product_id": "prod_a", "subject": "policy"},
        )
        assert first.status_code == 202
        assert second.status_code == 202
        assert first.json()["document_id"] == second.json()["document_id"]

        docs = await client.get(
            "/api/v1/documents", headers={"X-Tenant-ID": "tenant_a"}
        )
        assert docs.json()["total"] == 1


def test_celery_worker_uses_shared_embedding_service(monkeypatch):
    import app.core.celery_app as celery_module
    import app.services.ingest_service as ingest_mod
    from app.api import dependencies

    sentinel = object()
    captured = {}

    class FakeService:
        def __init__(self, embedding_service, document_chunks_collection, db_service):
            captured["embedding"] = embedding_service

        async def process_job_async(self, job_id):
            return job_id

    monkeypatch.setattr(dependencies, "get_embedding_service", lambda: sentinel)
    monkeypatch.setattr(ingest_mod, "IngestionService", FakeService)
    monkeypatch.setattr(celery_module, "DocumentChunksCollection", lambda: object())
    monkeypatch.setattr(celery_module, "DatabaseService", lambda: object())

    result = celery_module.process_document_job_celery.run("job-1")
    assert result == "job-1"
    assert captured["embedding"] is sentinel
