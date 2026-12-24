import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.dependencies import get_document_chunks_collection, get_inference_client
from app.api.v1 import (
    document_controller,
    ingest_controller,
    query_controller,
    status_controller,
)
from app.config import get_settings
from app.core.logger import setup_logger
from app.core.middleware import CorrelationIdMiddleware, TenantContextMiddleware
from app.db.database import init_db
from app.services.inference_client import InferenceUnavailable
from app.services.qdrant import QdrantClientService

settings = get_settings()

# Initialize the custom colored logger with correlation ID
setup_logger()

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    get_document_chunks_collection()
    inference_client = get_inference_client()
    try:
        if settings.VERIFY_INFERENCE_ON_STARTUP and settings.PYTHON_ENV != "test":
            await inference_client.verify()
        yield
    finally:
        await inference_client.aclose()
        QdrantClientService.reset_shared_client()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        description=(
            "Multi-tenant document ingestion and retrieval API service with "
            "vector isolation by tenant, product, and subject."
        ),
        lifespan=lifespan,
    )

    # CORS configuration (explicit origins; wildcard + credentials is rejected)
    cors_origins = settings.get_cors_origins()
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=(
                settings.CORS_ALLOW_CREDENTIALS and "*" not in cors_origins
            ),
            allow_methods=["*"],
            allow_headers=["*"],
        )
    app.add_middleware(TenantContextMiddleware)
    app.add_middleware(CorrelationIdMiddleware)

    @app.exception_handler(InferenceUnavailable)
    async def inference_unavailable_handler(
        request: Request, exc: InferenceUnavailable
    ) -> JSONResponse:
        logger.warning(
            "Inference service unavailable for %s %s: %s",
            request.method,
            request.url.path,
            exc,
        )
        return JSONResponse(
            status_code=503,
            content={"detail": "Inference service unavailable."},
        )

    @app.get("/")
    def root_check():
        return {"appName": "doc-nexus"}

    # Health check
    @app.get("/health", tags=["System"])
    async def health_check():
        return {
            "status": "healthy",
            "service": settings.PROJECT_NAME,
            "version": settings.VERSION,
        }

    # Include API Routers
    app.include_router(
        ingest_controller.router, prefix=settings.API_V1_PREFIX, tags=["Ingestion"]
    )
    app.include_router(
        status_controller.router, prefix=settings.API_V1_PREFIX, tags=["Ingestion"]
    )
    app.include_router(
        document_controller.router, prefix=settings.API_V1_PREFIX, tags=["Documents"]
    )
    app.include_router(
        query_controller.router, prefix=settings.API_V1_PREFIX, tags=["Query"]
    )

    return app


app = create_app()
