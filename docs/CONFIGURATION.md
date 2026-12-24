# doc-nexus Configuration Guide

Configuration is managed via Pydantic Settings (`app/config.py`) and loaded based on the `PYTHON_ENV` environment variable.

---

## 1. Environment File Selection

When `doc-nexus` boots:
1. `PYTHON_ENV` is checked (default is `local`).
2. The application looks for `app/.env.{PYTHON_ENV}` (e.g. `app/.env.local` or `app/.env.production`).
3. If `PYTHON_ENV=local` and `app/.env.local` does not exist, defaults are loaded from `app/.env.example` with a warning. In non-local environments system environment variables are used directly.

To get started:
```bash
cp app/.env.example app/.env.local
```

---

## 2. Configuration Settings Reference

| Variable | Type | Default | Description |
|---|---|---|---|
| `PYTHON_ENV` | `str` | `local` | Active environment identifier (`local`, `test`, `production`). |
| `PROJECT_NAME` | `str` | `doc-nexus` | Service name reported in root and health endpoints. |
| `VERSION` | `str` | `0.1.0` | API application version. |
| `API_V1_PREFIX` | `str` | `/api/v1` | URL prefix for v1 route controllers. |
| `DATABASE_URL` | `str` | `sqlite+aiosqlite:///./data/doc_nexus.db` | Async SQLAlchemy database connection string. |
| `DB_APP_ROLE` / `DB_APP_PASSWORD` | `str` | `doc_nexus_app` / *(empty)* | Non-owner Postgres application role provisioned by migrations; password must be supplied in Postgres deployments. |
| `STORAGE_DIR` | `str` | `./data/uploads` | Filesystem root directory for raw document uploads. |
| `MAX_UPLOAD_SIZE_BYTES` | `int` | `10485760` | Maximum accepted upload size; larger uploads return HTTP 413. |
| `QDRANT_URL` | `Optional[str]` | `None` | Remote Qdrant server URL (e.g., `http://localhost:6333`). If unset, an in-memory embedded instance is used. |
| `QDRANT_PATH` | `Optional[str]` | `None` | Local on-disk Qdrant path when not using a server. |
| `QDRANT_API_KEY` | `Optional[str]` | `None` | Authentication key for secure Qdrant clusters. |
| `QDRANT_COLLECTION_NAME` | `str` | `doc_nexus_chunks` | Name of the primary vector collection in Qdrant. |
| `INFERENCE_BASE_URL` | `str` | `http://localhost:7997` | Shared inference sidecar base URL (or use per-role URLs: `INFERENCE_EMBED_URL`, `INFERENCE_RERANK_URL`, `INFERENCE_RELEVANCE_URL`, `INFERENCE_NLI_URL`). |
| `INFERENCE_EMBEDDING_DIM` | `int` | `384` | Expected embedding dimension verified at startup. |
| `VERIFY_INFERENCE_ON_STARTUP` | `bool` | `true` | Fail startup if required inference roles are unavailable (skipped in `PYTHON_ENV=test`). |
| `RERANKER_CONFIDENCE_THRESHOLD` | `float` | `0.35` | Abstention threshold applied to cross-encoder scores. |
| `CORS_ORIGINS` | `str` | *(empty)* | Comma-separated explicit allowed origins; empty disables CORS. Wildcard with credentials is never enabled. |
| `CORS_ALLOW_CREDENTIALS` | `bool` | `false` | Allow credentials only with explicit non-wildcard origins. |
| `EMBEDDING_MODEL_NAME` | `str` | `all-MiniLM-L6-v2` | Expected embedding model identifier for inference verification. |
| `EMBEDDING_DIMENSION` | `int` | `384` | Dimensionality of dense embedding vectors. |
| `CHUNK_SIZE` | `int` | `500` | Target character size for text chunks. |
| `CHUNK_OVERLAP` | `int` | `100` | Character overlap window between consecutive chunks. |

---

## 3. Docker Compose Settings

`docker-compose.yml` reads root-level variables (see [`.env.example`](../.env.example)):

| Variable | Default | Description |
|---|---|---|
| `POSTGRES_PASSWORD` | `postgres` | Owner role password for the bundled Postgres container. |
| `DB_APP_ROLE` | `doc_nexus_app` | Non-owner runtime DB role. |
| `DB_APP_PASSWORD` | *(required)* | Password for the runtime DB role; required by the migrate and API services. |
| `INFERENCE_BASE_URL` | `http://host.docker.internal:7997` | Host inference sidecar endpoint from inside the API container. |
| `CORS_ORIGINS` | *(empty)* | Explicit allowed origins for the API container. |

The `migrate` service runs `alembic upgrade head` as the Postgres owner before the API starts as `doc_nexus_app`. Postgres schema creation is skipped in `init_db` for non-SQLite databases.

---

## 4. Celery & Asynchronous Task Settings

Celery settings are read from process environment variables:

| Variable | Default | Description |
|---|---|---|
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | URL for the Celery message broker. |
| `CELERY_RESULT_BACKEND` | `redis://localhost:6379/1` | URL for storing Celery task results. |

*Note: In `trigger_type=celery` mode, if the broker is unreachable, tasks automatically degrade to `asyncio` execution.*
