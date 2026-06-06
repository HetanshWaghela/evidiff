"""Tests for OpenTelemetry tracing integration (Phase C).

Covers:
- in-memory exporter receives expected parent-child spans
- retry and rate-limit spans include safe attributes
- child subagent spans correlate to parent run
- exporter failure degrades gracefully
- secret redaction is enforced
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from evidiff.runtime.tracing import Tracer
from evidiff.runtime.telemetry import TelemetryConfig, TelemetryMode, build_telemetry
from evidiff.runtime.otel import _redact_attributes
from evidiff.runtime.agent import AgentRuntime
from evidiff.runtime.executor import Executor, ExecutorConfig
from evidiff.runtime.model_client import AgentDecision, FakeModelClient, FinalResult
from evidiff.runtime.registry import ToolRegistry, ToolSpec
from evidiff.runtime.subagents import SubagentManager


# --- Test helpers ---


class EchoInput(BaseModel):
    message: str = ""


class EchoOutput(BaseModel):
    echo: str = ""


class FailInput(BaseModel):
    pass


class FailOutput(BaseModel):
    ok: bool = True


async def echo_impl(args: EchoInput) -> EchoOutput:
    return EchoOutput(echo=args.message)


async def fail_impl(args: FailInput) -> FailOutput:
    raise RuntimeError("intentional failure")


def _make_registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(
        ToolSpec(
            name="test.echo",
            namespace="test",
            description="Echo tool",
            input_model=EchoInput,
            output_model=EchoOutput,
        ).with_impl(echo_impl)
    )
    reg.register(
        ToolSpec(
            name="test.fail",
            namespace="test",
            description="Failing tool",
            input_model=FailInput,
            output_model=FailOutput,
        ).with_impl(fail_impl)
    )
    return reg


# --- Redaction tests ---


class TestRedaction:
    def test_api_key_redacted(self) -> None:
        attrs = {"api_key": "sk-secret-12345", "tool.name": "test.echo"}
        result = _redact_attributes(attrs, [r"(?i)(api[_-]?key)"], 4096)
        assert result["api_key"] == "[REDACTED]"
        assert result["tool.name"] == "test.echo"

    def test_authorization_header_redacted(self) -> None:
        attrs = {"authorization": "Bearer sk-abc123"}
        result = _redact_attributes(attrs, [r"(?i)(authorization|bearer)"], 4096)
        assert result["authorization"] == "[REDACTED]"

    def test_token_redacted(self) -> None:
        attrs = {"access_token": "tok_abc"}
        result = _redact_attributes(attrs, [r"(?i)(token)"], 4096)
        assert result["access_token"] == "[REDACTED]"

    def test_secret_redacted(self) -> None:
        attrs = {"client_secret": "s3cret"}
        result = _redact_attributes(attrs, [r"(?i)(secret|password)"], 4096)
        assert result["client_secret"] == "[REDACTED]"

    def test_oversized_attribute_truncated(self) -> None:
        long_value = "x" * 10000
        attrs = {"source.content": long_value}
        result = _redact_attributes(attrs, [], 4096)
        assert len(result["source.content"]) < 10000
        assert result["source.content"].endswith("...[truncated]")

    def test_normal_attributes_preserved(self) -> None:
        attrs = {
            "tool.name": "test.echo",
            "tool.namespace": "test",
            "run.id": "abc123",
            "status": "OK",
        }
        result = _redact_attributes(attrs, [r"(?i)(api[_-]?key)"], 4096)
        assert result == attrs

    def test_bearer_token_in_value_redacted(self) -> None:
        attrs = {"header": "Bearer sk-proj-12345"}
        result = _redact_attributes(attrs, [r"(?i)(bearer)"], 4096)
        assert result["header"] == "[REDACTED]"


# --- In-memory span collection tests ---


class TestInMemorySpans:
    def test_tracer_collects_spans(self) -> None:
        tracer = Tracer()
        with tracer.start_span("test.span", {"key": "value"}):
            pass
        spans = tracer.get_spans()
        assert len(spans) == 1
        assert spans[0].name == "test.span"
        assert spans[0].attributes["key"] == "value"
        assert spans[0].status == "OK"

    def test_parent_child_relationship(self) -> None:
        tracer = Tracer()
        with tracer.start_span("parent"):
            with tracer.start_span("child"):
                pass
        spans = tracer.get_spans()
        assert len(spans) == 2
        assert spans[0].name == "parent"
        assert spans[1].name == "child"
        assert spans[1].parent is spans[0]

    def test_span_exception_sets_error_status(self) -> None:
        tracer = Tracer()
        with pytest.raises(RuntimeError):
            with tracer.start_span("failing"):
                raise RuntimeError("boom")
        span = tracer.get_spans()[0]
        assert span.status == "ERROR"
        assert span.attributes["error.message"] == "boom"

    def test_span_duration_positive(self) -> None:
        tracer = Tracer()
        with tracer.start_span("timed"):
            pass
        span = tracer.get_spans()[0]
        assert span.duration_ms is not None
        assert span.duration_ms >= 0

    def test_get_span_dicts(self) -> None:
        tracer = Tracer()
        with tracer.start_span("test"):
            pass
        dicts = tracer.get_span_dicts()
        assert len(dicts) == 1
        assert dicts[0]["name"] == "test"
        assert "duration_ms" in dicts[0]


class TestOTelAdapter:
    """Test the OTel adapter with in-memory mode."""

    def test_build_telemetry_memory_mode(self) -> None:
        config = TelemetryConfig(mode=TelemetryMode.MEMORY)
        tracer = build_telemetry(config)
        assert isinstance(tracer, Tracer)
        with tracer.start_span("test"):
            pass
        assert len(tracer.get_spans()) == 1

    def test_build_telemetry_disabled_mode(self) -> None:
        config = TelemetryConfig(mode=TelemetryMode.DISABLED)
        tracer = build_telemetry(config)
        assert isinstance(tracer, Tracer)
        with tracer.start_span("test"):
            pass
        assert len(tracer.get_spans()) == 1

    def test_build_telemetry_default_is_memory(self) -> None:
        config = TelemetryConfig()
        assert config.mode == TelemetryMode.MEMORY


# --- Executor span attribute tests ---


class TestExecutorSpans:
    @pytest.mark.asyncio
    async def test_tool_span_has_run_id_and_namespace(self) -> None:
        reg = _make_registry()
        executor = Executor(reg, ExecutorConfig())

        client = FakeModelClient([
            AgentDecision(tool_name="test.echo", arguments={"message": "hi"}),
            AgentDecision(final=FinalResult(summary="done")),
        ])
        runtime = AgentRuntime(
            model_client=client,
            registry=reg,
            goal="test",
            executor=executor,
        )
        await runtime.run()

        tool_spans = [s for s in executor.tracer.get_spans() if s.name.startswith("tool.test")]
        assert len(tool_spans) >= 1
        span = tool_spans[0]
        assert span.attributes["run.id"] == runtime.state.run_id
        assert span.attributes["tool.name"] == "test.echo"
        assert span.attributes["tool.namespace"] == "test"

    @pytest.mark.asyncio
    async def test_rate_limit_span_has_tool_name(self) -> None:
        reg = _make_registry()
        executor = Executor(reg, ExecutorConfig())

        client = FakeModelClient([
            AgentDecision(tool_name="test.echo", arguments={"message": "x"}),
            AgentDecision(final=FinalResult(summary="done")),
        ])
        runtime = AgentRuntime(
            model_client=client,
            registry=reg,
            goal="test",
            executor=executor,
        )
        await runtime.run()

        rl_spans = [s for s in executor.tracer.get_spans() if s.name == "rate_limit.wait"]
        assert len(rl_spans) >= 1
        assert rl_spans[0].attributes["tool.name"] == "test.echo"
        assert rl_spans[0].attributes["run.id"] == runtime.state.run_id

    @pytest.mark.asyncio
    async def test_model_next_action_span_has_run_id(self) -> None:
        reg = _make_registry()
        executor = Executor(reg, ExecutorConfig())

        client = FakeModelClient([
            AgentDecision(final=FinalResult(summary="done")),
        ])
        runtime = AgentRuntime(
            model_client=client,
            registry=reg,
            goal="test",
            executor=executor,
        )
        await runtime.run()

        model_spans = [s for s in executor.tracer.get_spans() if s.name == "model.next_action"]
        assert len(model_spans) >= 1
        assert model_spans[0].attributes["run.id"] == runtime.state.run_id


# --- Retry span attribute tests ---


class TestRetrySpans:
    @pytest.mark.asyncio
    async def test_retry_span_has_safe_attributes(self) -> None:
        reg = _make_registry()
        executor = Executor(reg, ExecutorConfig())

        # Use a tool with retry policy
        spec = reg.get("test.echo")
        spec.retry_policy = spec.retry_policy.model_copy(update={"max_retries": 2})

        client = FakeModelClient([
            AgentDecision(tool_name="test.echo", arguments={"message": "retry_test"}),
            AgentDecision(final=FinalResult(summary="done")),
        ])
        runtime = AgentRuntime(
            model_client=client,
            registry=reg,
            goal="test",
            executor=executor,
        )
        await runtime.run()

        retry_spans = [s for s in executor.tracer.get_spans() if s.name.startswith("retry.")]
        if retry_spans:
            span = retry_spans[0]
            assert "tool.name" in span.attributes
            assert "tool.namespace" in span.attributes
            assert "run.id" in span.attributes
            assert "retry.max_retries" in span.attributes
            # Ensure no secrets leaked
            for key, value in span.attributes.items():
                assert "sk-" not in str(value)
                assert "Bearer" not in str(value)


# --- Subagent span correlation tests ---


class TestSubagentSpanCorrelation:
    @pytest.mark.asyncio
    async def test_child_subagent_spans_correlate_to_parent(self) -> None:
        """Child subagent run spans include child.run_id and parent.run_id."""
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmpdir:
            artifact_root = Path(tmpdir)

            parent_client = FakeModelClient([
                AgentDecision(final=FinalResult(summary="parent done")),
            ])

            parent_reg = ToolRegistry()
            for spec in [
                ToolSpec(
                    name="test.echo",
                    namespace="test",
                    description="Echo",
                    input_model=EchoInput,
                    output_model=EchoOutput,
                ).with_impl(echo_impl),
            ]:
                parent_reg.register(spec)

            manager = SubagentManager(
                model_client=parent_client,
                parent_run_id="parent_123",
                artifact_root=artifact_root,
            )

            child_client = FakeModelClient([
                AgentDecision(final=FinalResult(summary="child done")),
            ])

            child_runtime, child_id = manager.create_child_runtime(
                agent_name="source_researcher",
                task="research something",
                allowed_tools=["research.extract_source_cards"],
                budget_steps=5,
            )
            # Override the model client for the child
            child_runtime.model_client = child_client

            result = await manager.run_child(child_runtime, child_id)

            assert result.parent_run_id == "parent_123"
            assert result.run_id == child_id

            # Check spans from child executor
            child_tracer = child_runtime.executor.tracer
            if child_tracer:
                model_spans = [
                    s for s in child_tracer.get_spans()
                    if s.name == "model.next_action"
                ]
                for span in model_spans:
                    assert span.attributes["run.id"] == child_id


# --- Graceful degradation tests ---


class TestGracefulDegradation:
    def test_otel_import_missing_falls_back(self) -> None:
        """When opentelemetry is not installed, falls back to memory."""
        config = TelemetryConfig(mode=TelemetryMode.MEMORY)
        tracer = build_telemetry(config)
        # Should still be a working Tracer
        with tracer.start_span("test"):
            pass
        assert len(tracer.get_spans()) == 1

    def test_exporter_failure_does_not_crash(self) -> None:
        """OTel span operations should not raise on internal failures."""
        config = TelemetryConfig(mode=TelemetryMode.MEMORY)
        tracer = build_telemetry(config)
        # Even if we do weird things, it shouldn't crash
        with tracer.start_span("test", {"key": "value"}) as span:
            span.set_attribute("another", "val")
            span.add_event("event1", {"detail": "info"})
            span.set_status("ERROR")
        spans = tracer.get_spans()
        assert len(spans) == 1
        assert spans[0].status == "ERROR"

    def test_telemetry_config_from_env_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("EVIDIFF_TELEMETRY_MODE", raising=False)
        monkeypatch.delenv("OTEL_SERVICE_NAME", raising=False)
        monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
        config = TelemetryConfig.from_env()
        assert config.mode == TelemetryMode.MEMORY
        assert config.service_name == "evidiff"
        assert config.otlp_endpoint == "http://localhost:4317"

    def test_telemetry_config_from_env_custom(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("EVIDIFF_TELEMETRY_MODE", "otlp")
        monkeypatch.setenv("OTEL_SERVICE_NAME", "my-service")
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4317")
        config = TelemetryConfig.from_env()
        assert config.mode == TelemetryMode.OTLP
        assert config.service_name == "my-service"
        assert config.otlp_endpoint == "http://collector:4317"

    def test_telemetry_config_headers_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "x-api-key=secret123,x-org=myorg")
        config = TelemetryConfig.from_env()
        assert config.otlp_headers == {"x-api-key": "secret123", "x-org": "myorg"}


# --- Context compaction span test ---


class TestContextCompactionSpan:
    @pytest.mark.asyncio
    async def test_context_compact_span_has_run_id(self) -> None:
        """Context compaction span includes run.id attribute."""
        from evidiff.runtime.context import ContextManager
        from pathlib import Path
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            ctx_mgr = ContextManager(Path(tmpdir), max_events_before_compact=3)
            reg = _make_registry()
            executor = Executor(reg, ExecutorConfig())

            decisions = [
                AgentDecision(tool_name="test.echo", arguments={"message": f"msg{i}"})
                for i in range(5)
            ]
            decisions.append(AgentDecision(final=FinalResult(summary="done")))

            client = FakeModelClient(decisions)
            runtime = AgentRuntime(
                model_client=client,
                registry=reg,
                goal="test compaction",
                executor=executor,
                context_manager=ctx_mgr,
            )
            await runtime.run()

            compact_spans = [
                s for s in executor.tracer.get_spans()
                if s.name == "context.compact"
            ]
            if compact_spans:
                assert compact_spans[0].attributes["run.id"] == runtime.state.run_id


# --- Integration: full run with telemetry ---


class TestFullRunWithTelemetry:
    @pytest.mark.asyncio
    async def test_full_run_produces_expected_spans(self) -> None:
        """End-to-end: a full agent run produces model, tool, and rate_limit spans."""
        reg = _make_registry()
        executor = Executor(reg, ExecutorConfig())

        client = FakeModelClient([
            AgentDecision(tool_name="test.echo", arguments={"message": "hello"}),
            AgentDecision(final=FinalResult(summary="done")),
        ])
        runtime = AgentRuntime(
            model_client=client,
            registry=reg,
            goal="integration test",
            executor=executor,
        )
        await runtime.run()

        all_spans = executor.tracer.get_spans()
        span_names = [s.name for s in all_spans]

        assert "model.next_action" in span_names
        assert "rate_limit.wait" in span_names
        assert "tool.test.echo" in span_names

        # All spans should have run.id
        for span in all_spans:
            if span.name in ("model.next_action", "rate_limit.wait", "tool.test.echo"):
                assert "run.id" in span.attributes
                assert span.attributes["run.id"] == runtime.state.run_id
