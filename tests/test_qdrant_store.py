from qdrant_client import QdrantClient

from app.services.chunker import DocumentChunk
from app.services.embeddings.sentence_transformer import (
    DeterministicMockEmbeddingService,
)
from app.services.qdrant import DocumentChunksCollection, QdrantClientService


def test_qdrant_store_tenant_isolation():
    client = QdrantClient(":memory:")
    client_service = QdrantClientService(client=client)
    embedder = DeterministicMockEmbeddingService(dimension=64)
    store = DocumentChunksCollection(
        client_service=client_service, collection_name="test_col", dimension=64
    )

    chunk_a = DocumentChunk(
        chunk_id="chk_a1",
        document_id="doc_a",
        tenant_id="tenant_alpha",
        product_id="prod_crm",
        subject="billing",
        filename="crm_billing.txt",
        text="Invoice payment guidelines for CRM users.",
    )

    chunk_b = DocumentChunk(
        chunk_id="chk_b1",
        document_id="doc_b",
        tenant_id="tenant_beta",
        product_id="prod_analytics",
        subject="metrics",
        filename="metrics.txt",
        text="Telemetry data collection pipeline.",
    )

    embeddings_a = embedder.embed_texts([chunk_a.text])
    embeddings_b = embedder.embed_texts([chunk_b.text])

    store.upsert_chunks([chunk_a], embeddings_a)
    store.upsert_chunks([chunk_b], embeddings_b)

    # 1. Query as tenant_alpha
    query_vec = embedder.embed_query("Invoice guidelines")
    results_alpha = store.search(
        query_vector=query_vec,
        tenant_id="tenant_alpha",
        limit=5,
    )
    assert len(results_alpha) == 1
    assert results_alpha[0].chunk_id == "chk_a1"
    assert results_alpha[0].metadata["tenant_id"] == "tenant_alpha"

    # 2. Query as tenant_beta with the same query -> MUST NOT return chunk_a
    results_beta = store.search(
        query_vector=query_vec,
        tenant_id="tenant_beta",
        limit=5,
    )
    # chunk_a must not be visible to tenant_beta
    for r in results_beta:
        assert r.metadata["tenant_id"] == "tenant_beta"
        assert r.chunk_id != "chk_a1"

    # 3. Query with product_id filter
    results_crm = store.search(
        query_vector=query_vec,
        tenant_id="tenant_alpha",
        product_id="prod_crm",
        limit=5,
    )
    assert len(results_crm) == 1

    results_wrong_prod = store.search(
        query_vector=query_vec,
        tenant_id="tenant_alpha",
        product_id="non_existent_prod",
        limit=5,
    )
    assert len(results_wrong_prod) == 0


def test_qdrant_store_hybrid_rrf_search():
    from app.services.embeddings.inference_embedding import (
        DeterministicMockDualEmbeddingService,
    )

    client = QdrantClient(":memory:")
    client_service = QdrantClientService(client=client)
    embedder = DeterministicMockDualEmbeddingService(dimension=64)
    store = DocumentChunksCollection(
        client_service=client_service, collection_name="test_col_hybrid", dimension=64
    )

    chunk_1 = DocumentChunk(
        chunk_id="chk_h1",
        document_id="doc_1",
        tenant_id="tenant_x",
        product_id="prod_app",
        subject="faq",
        filename="faq.md",
        text="Refunds must be requested within 30 days of purchase.",
    )

    chunk_2 = DocumentChunk(
        chunk_id="chk_h2",
        document_id="doc_2",
        tenant_id="tenant_y",
        product_id="prod_app",
        subject="faq",
        filename="faq_other.md",
        text="Refunds for other tenants only.",
    )

    dense_1, sparse_1 = embedder.embed_texts_dual([chunk_1.text])
    dense_2, sparse_2 = embedder.embed_texts_dual([chunk_2.text])

    store.upsert_chunks([chunk_1], dense_1, sparse_embeddings=sparse_1)
    store.upsert_chunks([chunk_2], dense_2, sparse_embeddings=sparse_2)

    q_dense, q_sparse = embedder.embed_query_dual("When can I request refunds?")
    results = store.search(
        query_vector=q_dense,
        tenant_id="tenant_x",
        sparse_vector=q_sparse,
        limit=5,
    )

    assert len(results) == 1
    assert results[0].chunk_id == "chk_h1"
    assert results[0].metadata["tenant_id"] == "tenant_x"
