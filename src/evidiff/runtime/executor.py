"""Centralized executor with policy, rate limit, trace, retry ordering."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from evidiff.runtime.errors import (
    PolicyDeniedError,
)
from evidiff.runtime.events import BaseEvent
from evidiff.runtime.policy import PolicyChecker, PolicyConfig
from evidiff.runtime.rate_limit import RateLimiter
from evidiff.runtime.registry import ToolRegistry, ToolSpec
from evidiff.runtime.retry import retry_with_backoff
from evidiff.runtime.tracing import Tracer
from evidiff.runtime.agent import ToolResult


class ExecutorConfig(BaseModel):
    """Configuration for the executor."""

    policy: PolicyConfig | None = None
    rate_limit_rps: float = 10.0
    rate_limit_burst: int = 20
    enable_tracing: bool = True


class Executor:
    """Centralized tool executor with ordering:
    schema validation -> state visibility -> policy -> rate limit ->
    trace -> retry if safe -> tool -> output validation -> event append.
    """

    def __init__(
        self,
        registry: ToolRegistry,
        config: ExecutorConfig | None = None,
    ) -> None:
        self.registry = registry
        self.config = config or ExecutorConfig()
        self.policy = PolicyChecker(self.config.policy)
        self.rate_limiter = RateLimiter(
            self.config.rate_limit_rps, self.config.rate_limit_burst
        )
        self.tracer = Tracer() if self.config.enable_tracing else None
        self.events: list[BaseEvent] = []
        self._run_id: str | None = None

    def set_run_id(self, run_id: str) -> None:
        """Set the current run ID for span attributes."""
        self._run_id = run_id

    async def execute(
        self,
        tool_name: str,
        args: dict[str, Any],
        visible_tools: list[str] | None = None,
    ) -> ToolResult:
        """Execute a tool through the full pipeline."""
        spec = self.registry.get(tool_name)

        # 1. Schema validation (input)
        try:
            validated_args = spec.input_model.model_validate(args)
        except Exception as e:
            return ToolResult(
                tool_name=tool_name,
                error=f"Input validation error: {e}",
            )

        # 2. State visibility check
        if visible_tools and tool_name not in visible_tools:
            return ToolResult(
                tool_name=tool_name,
                error=f"Tool {tool_name} not visible in current state",
            )

        # 3. Policy check
        try:
            self.policy.check_tool(spec, validated_args)
        except PolicyDeniedError as e:
            return ToolResult(tool_name=tool_name, error=f"Policy denied: {e}")

        # 4. Rate limit
        if self.tracer:
            with self.tracer.start_span(
                "rate_limit.wait",
                {
                    "tool.name": tool_name,
                    "tool.namespace": spec.namespace,
                    "run.id": self._run_id or "",
                },
            ):
                await self.rate_limiter.acquire()
        else:
            await self.rate_limiter.acquire()

        # 5. Trace
        span_context = None
        if self.tracer:
            span_context = self.tracer.start_span(
                f"tool.{tool_name}",
                {
                    "tool.name": tool_name,
                    "tool.namespace": spec.namespace,
                    "run.id": self._run_id or "",
                },
            )

        try:
            if span_context:
                with span_context:
                    result = await self._execute_with_retry(spec, validated_args)
            else:
                result = await self._execute_with_retry(spec, validated_args)

            # 6. Output validation
            if result.error:
                return result
            try:
                raw_output = (
                    result.output.model_dump()
                    if hasattr(result.output, "model_dump")
                    else result.output
                )
                validated_output = spec.output_model.model_validate(raw_output)
            except Exception as e:
                return ToolResult(
                    tool_name=tool_name,
                    error=f"Output validation error: {e}",
                )
            return ToolResult(
                tool_name=tool_name,
                output=validated_output,
                artifact_ids=result.artifact_ids,
            )

        except Exception as e:
            return ToolResult(tool_name=tool_name, error=f"Execution error: {e}")

    async def _execute_with_retry(
        self, spec: ToolSpec, args: Any
    ) -> ToolResult:
        """Execute tool with retry if retry-safe."""
        if spec._impl is None:
            return ToolResult(
                tool_name=spec.name,
                error=f"No implementation for {spec.name}",
            )

        retry_attrs = {
            "tool.name": spec.name,
            "tool.namespace": spec.namespace,
            "run.id": self._run_id or "",
            "retry.max_retries": spec.retry_policy.max_retries,
        }

        if spec.retry_policy.max_retries > 0:
            try:
                if self.tracer:
                    with self.tracer.start_span(
                        f"retry.{spec.name}",
                        retry_attrs,
                    ):
                        output = await retry_with_backoff(
                            spec._impl, args, spec.retry_policy
                        )
                else:
                    output = await retry_with_backoff(
                        spec._impl, args, spec.retry_policy
                    )
                return ToolResult(tool_name=spec.name, output=output)
            except Exception as e:
                return ToolResult(tool_name=spec.name, error=str(e))
        else:
            try:
                output = await spec._impl(args)
                return ToolResult(tool_name=spec.name, output=output)
            except Exception as e:
                return ToolResult(tool_name=spec.name, error=str(e))
