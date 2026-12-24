"""Postgres Row-Level Security (RLS) context management for doc-nexus.

The service connects to Postgres as a non-owner role (``DB_APP_ROLE``), so the
RLS policies apply to every statement it runs. The active tenant for a transaction
is delivered to Postgres through custom transaction-local GUCs:

* ``app.current_tenant`` -- the tenant the caller is acting as.
* ``app.current_user``   -- caller user identity within that tenant (optional).
* ``app.rls_system``     -- ``'on'`` for trusted background jobs that operate across tenants.

Values are set as transaction-local settings (``set_config(..., is_local => true)``)
on every transaction begin via SQLAlchemy's ``after_begin`` event. Pooled connections
never leak one request's tenant context into the next. When dialect is SQLite (e.g. fast unit tests),
these GUC calls safely no-op.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Generator
from contextvars import ContextVar
from dataclasses import dataclass

from sqlalchemy import event, text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

ANONYMOUS_TENANT = "anonymous"

_TENANT_COLUMN = "tenant_id"
_USER_COLUMN = "user_id"
_MISSING = object()


@dataclass(frozen=True)
class RlsContext:
    tenant_id: str = ANONYMOUS_TENANT
    user_id: str | None = None
    system: bool = False


_current_rls_context: ContextVar[RlsContext | None] = ContextVar(
    "current_rls_context", default=None
)


def get_rls_context() -> RlsContext:
    """Return the active RLS context, defaulting to anonymous tenant."""
    return _current_rls_context.get() or RlsContext()


@contextlib.contextmanager
def rls_context(
    tenant_id: str | None,
    user_id: str | None = None,
    system: bool = False,
) -> Generator[RlsContext]:
    """Bind the RLS context (tenant/user/system) for the duration of the block."""
    ctx = RlsContext(
        tenant_id=tenant_id or ANONYMOUS_TENANT,
        user_id=user_id or None,
        system=system,
    )
    token = _current_rls_context.set(ctx)
    try:
        yield ctx
    finally:
        _current_rls_context.reset(token)


@contextlib.contextmanager
def system_rls_context() -> Generator[RlsContext]:
    """Cross-tenant system context for trusted background jobs."""
    with rls_context(tenant_id=ANONYMOUS_TENANT, system=True) as ctx:
        yield ctx


@event.listens_for(Session, "after_begin")
def _apply_rls_context(session, transaction, connection) -> None:
    """Bind tenant GUCs to the transaction that just began."""
    if connection.dialect.name != "postgresql":
        return
    ctx = get_rls_context()
    try:
        connection.execute(
            text("SELECT set_config('app.current_tenant', :tenant, true)"),
            {"tenant": ctx.tenant_id},
        )
        connection.execute(
            text("SELECT set_config('app.current_user', :user, true)"),
            {"user": ctx.user_id or ""},
        )
        connection.execute(
            text("SELECT set_config('app.rls_system', :system, true)"),
            {"system": "on" if ctx.system else "off"},
        )
    except Exception:
        logger.exception("Failed to apply RLS context to transaction; aborting transaction")
        raise


@event.listens_for(Session, "before_flush")
def _stamp_rls_identity(flush_context, session, instances) -> None:
    """Stamp tenant identity on new rows when callers leave them unset."""
    ctx = get_rls_context()
    if ctx.system:
        return
    for obj in flush_context.new:
        if getattr(obj, _TENANT_COLUMN, _MISSING) is _MISSING:
            continue
        if getattr(obj, _TENANT_COLUMN) is None:
            obj.tenant_id = ctx.tenant_id
        if (
            getattr(obj, _USER_COLUMN, _MISSING) is not _MISSING
            and getattr(obj, _USER_COLUMN) is None
            and ctx.user_id
        ):
            obj.user_id = ctx.user_id
