import logging
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logger import correlation_id_ctx_var
from app.core.rls import ANONYMOUS_TENANT, rls_context

logger = logging.getLogger(__name__)


class CorrelationIdMiddleware:
    """
    ASGI middleware that assigns a correlation ID (UUIDv4) to each request,
    stores it in contextvars for structured logging, attaches it to the response headers,
    and logs request completion with timing information.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        # Extract correlation ID from headers or generate a new UUID4
        correlation_id = ""
        for name, value in scope.get("headers", []):
            if name.lower() == b"x-correlation-id":
                correlation_id = value.decode("latin1")
                break

        if not correlation_id:
            correlation_id = str(uuid.uuid4())

        # Set the correlation ID in the context variable
        token = correlation_id_ctx_var.set(correlation_id)

        start_time = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message.get("status", 500)
                # Add the correlation ID to the response headers
                headers = list(message.get("headers", []))
                headers.append((b"x-correlation-id", correlation_id.encode("latin1")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            if scope["type"] == "http":
                end_time = time.perf_counter()
                process_time = end_time - start_time
                client = scope.get("client")
                client_ip = f"{client[0]}:{client[1]}" if client else "unknown"
                method = scope.get("method", "")
                path = scope.get("path", "")
                http_version = scope.get("http_version", "1.1")

                logger.info(
                    f'{client_ip} - "{method} {path} HTTP/{http_version}" {status_code} '
                    f"({process_time:.3f}s)"
                )
            correlation_id_ctx_var.reset(token)


class TenantContextMiddleware:
    """
    ASGI middleware that establishes the tenant RLS context for each request.
    Extracts X-Tenant-ID from headers and activates rls_context(tenant_id)
    so SQLAlchemy queries automatically bind the tenant GUC to Postgres transactions.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        tenant_id = ""
        for name, value in scope.get("headers", []):
            if name.lower() == b"x-tenant-id":
                tenant_id = value.decode("latin1").strip()
                break

        state = scope.setdefault("state", {})
        state["tenant_id"] = tenant_id or ANONYMOUS_TENANT

        with rls_context(tenant_id=tenant_id):
            await self.app(scope, receive, send)
