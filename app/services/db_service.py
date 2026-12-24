import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.database import AsyncSessionLocal

logger = logging.getLogger(__name__)


class DatabaseService:
    """
    Generic database service providing connection lifecycle and session management.
    Passed to domain services to provide transactional session scopes for model CRUD operations.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ):
        self._session_factory = session_factory

    @property
    def session_factory(self) -> async_sessionmaker[AsyncSession]:
        return (
            self._session_factory
            if self._session_factory is not None
            else AsyncSessionLocal
        )

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[AsyncSession, None]:
        """Provide a transactional async session scope."""
        async with self.session_factory() as s:
            try:
                yield s
            except Exception:
                await s.rollback()
                raise
