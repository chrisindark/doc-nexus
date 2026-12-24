from app.services.chunker import RecursiveCharacterChunker
from app.services.parsers.base import ParsedPage


def test_chunker_basic():
    chunker = RecursiveCharacterChunker(chunk_size=50, chunk_overlap=10)
    pages = [
        ParsedPage(
            page_number=1,
            text="Sentence one. Sentence two is slightly longer. Sentence three ends here.",
            metadata={"source": "test"}
        )
    ]
    chunks = chunker.chunk_document(
        pages=pages,
        document_id="doc_1",
        tenant_id="tenant_a",
        product_id="prod_1",
        filename="test.txt",
        subject="support",
    )

    assert len(chunks) > 0
    for chunk in chunks:
        assert chunk.document_id == "doc_1"
        assert chunk.tenant_id == "tenant_a"
        assert chunk.product_id == "prod_1"
        assert chunk.subject == "support"
        assert chunk.page_number == 1
        assert len(chunk.text) <= 60  # close to chunk_size


def test_chunker_multiple_pages():
    chunker = RecursiveCharacterChunker(chunk_size=100, chunk_overlap=20)
    pages = [
        ParsedPage(page_number=1, text="Page 1 text content."),
        ParsedPage(page_number=2, text="Page 2 different content."),
    ]
    chunks = chunker.chunk_document(
        pages=pages,
        document_id="doc_2",
        tenant_id="tenant_b",
        product_id="prod_2",
        filename="multipage.txt",
    )

    assert len(chunks) == 2
    assert chunks[0].page_number == 1
    assert chunks[1].page_number == 2
    assert chunks[0].chunk_index == 0
    assert chunks[1].chunk_index == 1
