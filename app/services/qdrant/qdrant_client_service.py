import logging
import os
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http import models

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


class QdrantClientService:
    """
    Generic Qdrant client service providing collection-agnostic vector database operations.
    Encapsulates connection management, connection pooling, and low-level CRUD operations.
    Maintains a shared client connection to enable pooling and avoid redundant connection overhead.
    """

    _shared_client: QdrantClient | None = None

    @classmethod
    def get_shared_client(
        cls,
        url: str | None = None,
        api_key: str | None = None,
    ) -> QdrantClient:
        """Get or initialize the shared singleton QdrantClient instance."""
        if cls._shared_client is None:
            qdrant_url = url or getattr(settings, "QDRANT_URL", None)
            qdrant_path = getattr(settings, "QDRANT_PATH", None)
            if qdrant_url:
                logger.info(f"Connecting to Qdrant at {qdrant_url}")
                cls._shared_client = QdrantClient(
                    url=qdrant_url,
                    api_key=api_key or getattr(settings, "QDRANT_API_KEY", None),
                )
            elif qdrant_path:
                logger.info(f"Using Qdrant storage path at {qdrant_path}")
                cls._shared_client = QdrantClient(path=qdrant_path)
            elif os.getenv("QDRANT_URL"):
                qdrant_url = os.getenv("QDRANT_URL")
                logger.info(f"Connecting to Qdrant at {qdrant_url}")
                cls._shared_client = QdrantClient(
                    url=qdrant_url,
                    api_key=api_key or os.getenv("QDRANT_API_KEY"),
                )
            else:
                logger.info("Using in-memory Qdrant client instance")
                cls._shared_client = QdrantClient(":memory:")
        return cls._shared_client

    @classmethod
    def reset_shared_client(cls) -> None:
        """Reset the shared client (e.g. for testing or reconfiguration)."""
        if cls._shared_client is not None:
            try:
                cls._shared_client.close()
            except Exception as e:
                logger.warning(f"Error closing shared Qdrant client: {e}")
            cls._shared_client = None

    def __init__(
        self,
        url: str | None = None,
        api_key: str | None = None,
        client: QdrantClient | None = None,
    ) -> None:
        if client is not None:
            self.client = client
        elif url is not None or api_key is not None:
            self.client = QdrantClient(
                url=url,
                api_key=api_key,
            )
        else:
            self.client = self.get_shared_client()

    def close(self) -> None:
        """Close Qdrant client connection."""
        try:
            self.client.close()
        except Exception:
            logger.exception("Failed to close Qdrant client connection")

    def get_collections(self) -> list[str]:
        """List all collection names in Qdrant."""
        collections_response = self.client.get_collections()
        return [c.name for c in collections_response.collections]

    def collection_exists(self, collection_name: str) -> bool:
        """Check if a collection exists."""
        return bool(self.client.collection_exists(collection_name))

    def get_collection(self, collection_name: str) -> models.CollectionInfo:
        """Retrieve collection metadata and configuration."""
        return self.client.get_collection(collection_name)

    def create_collection(
        self,
        collection_name: str,
        vectors_config: Any,
        sparse_vectors_config: Any | None = None,
        on_disk_payload: bool = True,
        quantization_config: Any | None = None,
        **kwargs: Any,
    ) -> bool:
        """Create a collection with given vector and quantization configurations."""
        logger.info(f"Creating Qdrant collection: {collection_name}")
        return self.client.create_collection(
            collection_name=collection_name,
            vectors_config=vectors_config,
            sparse_vectors_config=sparse_vectors_config,
            on_disk_payload=on_disk_payload,
            quantization_config=quantization_config,
            **kwargs,
        )

    def delete_collection(self, collection_name: str, **kwargs: Any) -> bool:
        """Delete an existing collection."""
        logger.warning(f"Deleting Qdrant collection: {collection_name}")
        return self.client.delete_collection(collection_name=collection_name, **kwargs)

    @property
    def is_local(self) -> bool:
        """Check if the Qdrant client is running in local embedded mode (:memory: or path)."""
        backend = getattr(self.client, "_client", None)
        return backend is not None and type(backend).__name__ == "QdrantLocal"

    def create_payload_index(
        self,
        collection_name: str,
        field_name: str,
        field_schema: models.PayloadSchemaType,
        **kwargs: Any,
    ) -> Any:
        """
        Create an index on a payload field for fast filtering on server Qdrant.
        Skipped automatically when using local/in-memory Qdrant (which uses linear scans).
        """
        if self.is_local:
            logger.debug(
                "Skipping payload index creation for '%s' in local Qdrant mode",
                field_name,
            )
            return None

        return self.client.create_payload_index(
            collection_name=collection_name,
            field_name=field_name,
            field_schema=field_schema,
            **kwargs,
        )

    def scroll(
        self,
        collection_name: str,
        scroll_filter: models.Filter | None = None,
        limit: int = 1,
        with_payload: bool = True,
        with_vectors: bool = False,
        **kwargs: Any,
    ) -> tuple[list[models.Record], Any]:
        """Scroll points from collection matching filter criteria."""
        return self.client.scroll(
            collection_name=collection_name,
            scroll_filter=scroll_filter,
            limit=limit,
            with_payload=with_payload,
            with_vectors=with_vectors,
            **kwargs,
        )

    def query_points(
        self,
        collection_name: str,
        query: Any = None,
        using: str | None = None,
        prefetch: list[models.Prefetch] | None = None,
        query_filter: models.Filter | None = None,
        limit: int = 10,
        score_threshold: float | None = None,
        with_payload: bool = True,
        with_vectors: bool = False,
        **kwargs: Any,
    ) -> models.QueryResponse:
        """Query points using dense vector, sparse vector, or fusion query."""
        return self.client.query_points(
            collection_name=collection_name,
            query=query,
            using=using,
            prefetch=prefetch,
            query_filter=query_filter,
            limit=limit,
            score_threshold=score_threshold,
            with_payload=with_payload,
            with_vectors=with_vectors,
            **kwargs,
        )

    def upsert(
        self,
        collection_name: str,
        points: list[models.PointStruct],
        wait: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Upsert points into a collection."""
        return self.client.upsert(
            collection_name=collection_name,
            points=points,
            wait=wait,
            **kwargs,
        )

    def delete(
        self,
        collection_name: str,
        points_selector: models.Filter | list[str | int] | models.PointIdsList,
        wait: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Delete points from a collection using filter or ID list."""
        return self.client.delete(
            collection_name=collection_name,
            points_selector=points_selector,
            wait=wait,
            **kwargs,
        )
