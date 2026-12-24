import hashlib
import math

from app.config import get_settings
from app.services.embeddings.base import BaseEmbeddingService

settings = get_settings()


class SentenceTransformerEmbeddingService(BaseEmbeddingService):
    def __init__(
        self,
        model_name: str | None = None,
        dimension: int | None = None,
        device: str | None = None,
    ):
        self.model_name = model_name or settings.EMBEDDING_MODEL_NAME
        self.dimension = dimension or settings.EMBEDDING_DIMENSION
        self.device = device or settings.EMBEDDING_DEVICE
        self._model = None

    def _get_model(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
                self._model = SentenceTransformer(self.model_name, device=self.device)
            except Exception as e:
                raise RuntimeError(
                    f"Failed to load SentenceTransformer model '{self.model_name}': {e!s}"
                ) from e
        return self._model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._get_model()
        embeddings = model.encode(texts, normalize_embeddings=True)
        return embeddings.tolist()

    def embed_query(self, query: str) -> list[float]:
        model = self._get_model()
        embedding = model.encode(query, normalize_embeddings=True)
        return embedding.tolist()

    def get_dimension(self) -> int:
        return self.dimension


class DeterministicMockEmbeddingService(BaseEmbeddingService):
    """
    Lightweight deterministic mock embedding service for unit testing
    and environments where SentenceTransformer weights are not downloaded.
    Produces unit-length 384-dimensional vectors based on text SHA256 hashes.
    """
    def __init__(self, dimension: int = 384):
        self.dimension = dimension

    def _hash_vector(self, text: str) -> list[float]:
        vec = []
        # Generate pseudo-random numbers deterministically from string hashes
        seed_bytes = text.encode("utf-8")
        h = hashlib.sha256(seed_bytes).digest()
        for i in range(self.dimension):
            byte_val = h[i % len(h)]
            # modulate with position to get varied dimensions
            val = math.sin((byte_val + i) * 0.1)
            vec.append(val)
        # Normalize to unit length
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._hash_vector(t) for t in texts]

    def embed_query(self, query: str) -> list[float]:
        return self._hash_vector(query)

    def get_dimension(self) -> int:
        return self.dimension
