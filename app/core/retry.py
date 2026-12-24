import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar

from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")

RETRYABLE_EXCEPTIONS = (asyncio.TimeoutError, TimeoutError, ConnectionError, OSError)


def is_retryable_exception(exc: BaseException) -> bool:
    if isinstance(exc, asyncio.CancelledError):
        return False
    return isinstance(exc, RETRYABLE_EXCEPTIONS)


async def execute_with_retry(
    coro_fn: Callable[..., Coroutine[Any, Any, T]],
    *args: Any,
    timeout_seconds: float = 5.0,
    max_retries: int = 2,
    initial_backoff: float = 0.1,
    max_backoff: float = 2.0,
    retry_predicate: Callable[[BaseException], bool] | None = None,
    **kwargs: Any,
) -> T:
    """Executes an async callable with a per-attempt timeout and exponential jittered retries."""
    predicate = retry_predicate or is_retryable_exception

    retryer = AsyncRetrying(
        stop=stop_after_attempt(max_retries + 1) if max_retries > 0 else stop_after_attempt(1),
        wait=wait_exponential_jitter(
            multiplier=initial_backoff,
            max=max_backoff,
        ),
        retry=retry_if_exception(predicate),
        reraise=True,
    )

    async for attempt in retryer:
        with attempt:
            return await asyncio.wait_for(
                coro_fn(*args, **kwargs),
                timeout=timeout_seconds,
            )

    raise RuntimeError("execute_with_retry exhausted without returning or raising")
