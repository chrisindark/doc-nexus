from __future__ import annotations

import logging
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

import app.core.rls  # noqa: F401
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

engine_kwargs: dict = {
    "echo": False,
    "future": True,
}

if "postgresql" in settings.DATABASE_URL:
    engine_kwargs.update(
        {
            "pool_size": settings.DB_POOL_SIZE,
            "max_overflow": settings.DB_MAX_OVERFLOW,
            "pool_timeout": settings.DB_POOL_TIMEOUT,
            "pool_recycle": settings.DB_POOL_RECYCLE,
            "pool_pre_ping": settings.DB_POOL_PRE_PING,
        }
    )

engine = create_async_engine(
    settings.DATABASE_URL,
    **engine_kwargs,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

Base = declarative_base()


# Connection pool lifecycle diagnostics ported from echo-gate
@event.listens_for(engine.sync_engine, "checkout")
def receive_checkout(dbapi_connection, connection_record, connection_proxy):
    logger.debug("Database connection checked out from pool.")


@event.listens_for(engine.sync_engine, "checkin")
def receive_checkin(dbapi_connection, connection_record):
    logger.debug("Database connection returned to pool.")


@event.listens_for(engine.sync_engine, "invalidate")
def receive_invalidate(dbapi_connection, connection_record, exception):
    logger.error("Database connection invalidated due to error: %s", exception)


@event.listens_for(engine.sync_engine, "close")
def receive_close(dbapi_connection, connection_record):
    logger.debug("Database connection closed by pool.")


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


@asynccontextmanager
async def task_db_session(
    db_session: AsyncSession | None = None,
) -> AsyncGenerator[AsyncSession, None]:
    """Retrieve async database session for background/Celery tasks with system RLS context.

    Background tasks run in system mode: they are trusted jobs that operate
    across tenants, so the Postgres RLS context is set to system mode for the duration.
    """
    from app.core.rls import system_rls_context

    is_external = db_session is not None
    with system_rls_context():
        session = db_session if is_external else AsyncSessionLocal()
        try:
            yield session
        finally:
            if not is_external:
                await session.close()


async def init_db() -> None:
    # SQLite dev/test databases can be initialized directly; Postgres schemas are
    # owned by Alembic migrations and the app role lacks DDL privileges.
    if "sqlite" in settings.DATABASE_URL:
        db_path = settings.DATABASE_URL.replace("sqlite+aiosqlite:///", "")
        if "/" in db_path:
            os.makedirs(os.path.dirname(db_path), exist_ok=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    else:
        logger.info(
            "Skipping create_all for non-SQLite database; run Alembic migrations."
        )
