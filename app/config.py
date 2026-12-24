import logging
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Base directory pointing to the app/ folder
BASE_DIR = Path(__file__).resolve().parent

# Active environment: "local", "staging", "production" (defaults to "local")
PYTHON_ENV = os.getenv("PYTHON_ENV", "local")

# Path to the environment file inside app/ (e.g., app/.env.local)
ENV_FILE = BASE_DIR / f".env.{PYTHON_ENV}"

if not ENV_FILE.exists():
    example_file = BASE_DIR / ".env.example"
    if PYTHON_ENV == "local" and example_file.exists():
        load_dotenv(example_file)
        logger.warning(
            "Environment file %s not found; loaded defaults from %s. "
            "Copy it to app/.env.local and customize for your environment.",
            ENV_FILE,
            example_file.name,
        )
    else:
        logger.warning(
            "Environment file %s not found. Falling back to system environment variables.",
            ENV_FILE,
        )
else:
    load_dotenv(ENV_FILE)
    logger.info("Loaded environment: %s from %s", PYTHON_ENV, ENV_FILE.name)

# Optional fallback to app/.env if present
load_dotenv(BASE_DIR / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE if ENV_FILE.exists() else None,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    PYTHON_ENV: str = PYTHON_ENV
    PROJECT_NAME: str = "doc-nexus"
    VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"

    # Database
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/doc_nexus.db"
    DB_APP_ROLE: str = "doc_nexus_app"
    DB_APP_PASSWORD: str = ""
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 1800
    DB_POOL_PRE_PING: bool = True

    # Shared Inference Platform (Echo Gate sidecar)
    INFERENCE_BASE_URL: str = "http://localhost:7997"
    INFERENCE_EMBED_URL: str = ""
    INFERENCE_RERANK_URL: str = ""
    INFERENCE_RELEVANCE_URL: str = ""
    INFERENCE_NLI_URL: str = ""
    INFERENCE_TIMEOUT_SECONDS: float = 10.0
    INFERENCE_EMBED_TIMEOUT_SECONDS: float = 5.0
    INFERENCE_RERANK_TIMEOUT_SECONDS: float = 10.0
    INFERENCE_RELEVANCE_TIMEOUT_SECONDS: float = 5.0
    INFERENCE_NLI_TIMEOUT_SECONDS: float = 5.0
    INFERENCE_MAX_RETRIES: int = 2
    INFERENCE_EMBED_MODEL: str = ""
    INFERENCE_RERANK_MODEL: str = ""
    INFERENCE_RELEVANCE_MODEL: str = ""
    INFERENCE_NLI_MODEL: str = ""
    INFERENCE_EMBEDDING_DIM: int = 384
    USE_RERANKER_MODEL: bool = True
    USE_RELEVANCE_MODEL: bool = True
    USE_NLI_MODEL: bool = True
    RERANKER_CONFIDENCE_THRESHOLD: float = 0.35
    VERIFY_INFERENCE_ON_STARTUP: bool = True

    # HTTP / CORS / uploads
    CORS_ORIGINS: str = ""
    CORS_ALLOW_CREDENTIALS: bool = False
    MAX_UPLOAD_SIZE_BYTES: int = 10 * 1024 * 1024

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_TTL: int = 3600

    # Local file storage
    STORAGE_DIR: str = "./data/uploads"

    # Qdrant Vector DB
    # If QDRANT_URL is not set or empty, in-memory mode is used (ideal for dev/testing)
    QDRANT_URL: str | None = None
    QDRANT_PATH: str | None = None
    QDRANT_API_KEY: str | None = None
    QDRANT_COLLECTION_NAME: str = "doc_nexus_chunks"

    # Embeddings (Sentence Transformers)
    EMBEDDING_MODEL_NAME: str = "all-MiniLM-L6-v2"
    EMBEDDING_DIMENSION: int = 384
    EMBEDDING_DEVICE: str = "cpu"

    # Text Chunking
    CHUNK_SIZE: int = 500
    CHUNK_OVERLAP: int = 100

    def get_storage_path(self) -> Path:
        path = Path(self.STORAGE_DIR)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def get_cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
