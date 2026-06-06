"""Regression coverage for centralized execution policy and retries."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from evidiff.runtime.executor import Executor
from evidiff.runtime.registry import RetryPolicy, ToolRegistry, ToolSpec


class EmptyInput(BaseModel):
    pass


class CountOutput(BaseModel):
    attempts: int


@pytest.mark.asyncio
async def test_executor_retries_actual_retryable_failure() -> None:
    attempts = 0

    async def flaky(_: EmptyInput) -> CountOutput:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise TimeoutError("transient")
        return CountOutput(attempts=attempts)

    registry = ToolRegistry()
    registry.register(ToolSpec(
        name="test.flaky",
        namespace="test",
        input_model=EmptyInput,
        output_model=CountOutput,
        retry_policy=RetryPolicy(max_retries=1, base_delay_seconds=0),
    ).with_impl(flaky))

    result = await Executor(registry).execute("test.flaky", {})
    assert result.error is None
    assert result.output.attempts == 2


@pytest.mark.asyncio
async def test_executor_does_not_retry_non_retryable_failure() -> None:
    attempts = 0

    async def broken(_: EmptyInput) -> CountOutput:
        nonlocal attempts
        attempts += 1
        raise ValueError("permanent")

    registry = ToolRegistry()
    registry.register(ToolSpec(
        name="test.broken",
        namespace="test",
        input_model=EmptyInput,
        output_model=CountOutput,
        retry_policy=RetryPolicy(max_retries=3, base_delay_seconds=0),
    ).with_impl(broken))

    result = await Executor(registry).execute("test.broken", {})
    assert result.error == "permanent"
    assert attempts == 1
