"""Explicit degradation tracking for doc-nexus request and background pipelines.

When an optional cache layer (Redis or Qdrant hybrid) fails open, this module
tracks degradation within a ContextVar scope without interrupting the serving path.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

logger = logging.getLogger(__name__)

DEGRADATION_NONE = "none"
DEGRADATION_CACHE_BYPASSED = "cache_bypassed"

_cache_degraded: ContextVar[bool] = ContextVar("doc_nexus_cache_degraded", default=False)


@contextmanager
def cache_degradation_scope() -> Iterator[None]:
    """Reset the per-request cache degradation flag around a serving path."""
    token = _cache_degraded.set(False)
    try:
        yield
    finally:
        _cache_degraded.reset(token)


def mark_cache_degraded(reason: str) -> None:
    """Record that a cache layer degraded for the current request."""
    if not _cache_degraded.get():
        logger.warning(
            "Cache layer degraded (%s); proceeding with un-cached execution",
            reason,
        )
        _cache_degraded.set(True)


def is_cache_degraded() -> bool:
    """Return whether the current request had any cache degradation."""
    return _cache_degraded.get()
