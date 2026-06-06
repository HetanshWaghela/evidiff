"""Retry wrapper with exponential backoff."""

from __future__ import annotations

import asyncio
import random
from typing import Any, Callable

from evidiff.runtime.registry import RetryPolicy


async def retry_with_backoff(
    fn: Callable[..., Any],
    args: Any,
    retry_policy: RetryPolicy,
    retryable_errors: tuple[type[Exception], ...] = (Exception,),
) -> Any:
    """Execute fn with retry and exponential backoff.

    Only retries on retryable error types. Never retries on validation errors.
    """
    last_error = None
    delay = retry_policy.base_delay_seconds

    for attempt in range(retry_policy.max_retries + 1):
        try:
            return await fn(args)
        except retryable_errors as e:
            last_error = e
            if not should_retry(e, retry_policy):
                raise
            if attempt < retry_policy.max_retries:
                jitter = random.uniform(0, delay * 0.5)
                await asyncio.sleep(delay + jitter)
                delay = min(delay * 2, retry_policy.max_delay_seconds)

    if last_error is None:
        raise RuntimeError("Retry loop ended without a result or error")
    raise last_error


def should_retry(error: Exception, retry_policy: RetryPolicy) -> bool:
    """Check if an error should be retried based on policy."""
    error_type = type(error).__name__
    if error_type in retry_policy.retryable_error_types:
        return True
    # Always retry on rate limit and timeout
    if "RateLimit" in error_type or "Timeout" in error_type:
        return True
    return False
