from unittest.mock import MagicMock

import pytest
from starlette.responses import JSONResponse

from app.core.middleware import TenantContextMiddleware
from app.core.rls import (
    ANONYMOUS_TENANT,
    _apply_rls_context,
    _stamp_rls_identity,
    get_rls_context,
    rls_context,
    system_rls_context,
)
from app.db.models import Document, IngestionJob


def test_rls_context_manager():
    assert get_rls_context().tenant_id == ANONYMOUS_TENANT
    assert not get_rls_context().system

    with rls_context(tenant_id="tenant_abc", user_id="user_123"):
        ctx = get_rls_context()
        assert ctx.tenant_id == "tenant_abc"
        assert ctx.user_id == "user_123"
        assert not ctx.system

    # Verify context reset after with block
    assert get_rls_context().tenant_id == ANONYMOUS_TENANT


def test_system_rls_context():
    with system_rls_context():
        ctx = get_rls_context()
        assert ctx.system
        assert ctx.tenant_id == ANONYMOUS_TENANT

    assert not get_rls_context().system


def test_apply_rls_context_sqlite_noop():
    connection = MagicMock()
    connection.dialect.name = "sqlite"

    # Should safely return without executing set_config
    _apply_rls_context(session=MagicMock(), transaction=MagicMock(), connection=connection)
    connection.execute.assert_not_called()


def test_apply_rls_context_postgres_calls_set_config():
    connection = MagicMock()
    connection.dialect.name = "postgresql"

    with rls_context(tenant_id="tenant_corp", user_id="user_99"):
        _apply_rls_context(session=MagicMock(), transaction=MagicMock(), connection=connection)

    assert connection.execute.call_count == 3
    # Check that tenant and user were passed
    calls = connection.execute.call_args_list
    assert any(c.args[1].get("tenant") == "tenant_corp" for c in calls)
    assert any(c.args[1].get("user") == "user_99" for c in calls)
    assert any(c.args[1].get("system") == "off" for c in calls)


def test_apply_rls_context_failure_aborts_transaction():
    connection = MagicMock()
    connection.dialect.name = "postgresql"
    connection.execute.side_effect = RuntimeError("set_config failed")

    with pytest.raises(RuntimeError, match="set_config failed"):
        _apply_rls_context(
            session=MagicMock(), transaction=MagicMock(), connection=connection
        )


def test_stamp_rls_identity_on_new_models():
    doc = Document(filename="test.md", product_id="prod_1")
    job = IngestionJob(document_id="doc_1", product_id="prod_1")

    flush_context = MagicMock()
    flush_context.new = [doc, job]

    with rls_context(tenant_id="tenant_auto"):
        _stamp_rls_identity(flush_context, session=MagicMock(), instances=MagicMock())

    assert doc.tenant_id == "tenant_auto"
    assert job.tenant_id == "tenant_auto"


@pytest.mark.asyncio
async def test_tenant_context_middleware():
    async def dummy_app(scope, receive, send):
        ctx = get_rls_context()
        response = JSONResponse({
            "tenant_id": ctx.tenant_id,
            "scope_tenant": scope.get("state", {}).get("tenant_id")
        })
        await response(scope, receive, send)

    middleware = TenantContextMiddleware(dummy_app)

    # 1. Request with X-Tenant-ID header
    scope = {
        "type": "http",
        "headers": [(b"x-tenant-id", b"tenant_finance")],
        "state": {},
    }
    sent_messages = []
    async def receive():
        return {"type": "http.request"}
    async def send(msg):
        sent_messages.append(msg)

    await middleware(scope, receive, send)
    assert scope["state"]["tenant_id"] == "tenant_finance"

    # 2. Request without X-Tenant-ID defaults to anonymous
    scope_anon = {
        "type": "http",
        "headers": [],
        "state": {},
    }
    await middleware(scope_anon, receive, send)
    assert scope_anon["state"]["tenant_id"] == ANONYMOUS_TENANT
