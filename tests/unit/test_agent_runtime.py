"""Tests for AgentRuntime, FakeModelClient, and event recording."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from evidiff.runtime.agent import AgentRuntime, RunBudget
from evidiff.runtime.events import (
    EventType,
    ToolCallEvent,
)
from evidiff.runtime.model_client import AgentDecision, FakeModelClient, FinalResult
from evidiff.runtime.registry import AgentState, ToolRegistry, ToolSpec
from evidiff.tools.catalog import build_tool_catalog


# --- Test models ---


class EchoInput(BaseModel):
    message: str


class EchoOutput(BaseModel):
    echo: str


class NoopInput(BaseModel):
    pass


class NoopOutput(BaseModel):
    ok: bool = True


class SpawnOutput(BaseModel):
    status: str = "error"
    child_run_id: str = ""


# --- Helpers ---


async def echo_impl(args: EchoInput) -> EchoOutput:
    return EchoOutput(echo=args.message)


async def noop_impl(args: NoopInput) -> NoopOutput:
    return NoopOutput(ok=True)


async def fail_impl(args: NoopInput) -> NoopOutput:
    raise RuntimeError("intentional failure")


async def failed_spawn_impl(args: NoopInput) -> SpawnOutput:
    return SpawnOutput()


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
            name="test.noop",
            namespace="test",
            description="Noop tool",
            input_model=NoopInput,
            output_model=NoopOutput,
        ).with_impl(noop_impl)
    )
    reg.register(
        ToolSpec(
            name="test.fail",
            namespace="test",
            description="Failing tool",
            input_model=NoopInput,
            output_model=NoopOutput,
        ).with_impl(fail_impl)
    )
    return reg


# --- FakeModelClient tests ---


class TestFakeModelClient:
    def test_replays_scripted_decisions(self) -> None:
        decisions = [
            AgentDecision(tool_name="test.echo", arguments={"message": "hi"}),
            AgentDecision(final=FinalResult(summary="done")),
        ]
        client = FakeModelClient(decisions)
        assert client.call_count == 0

    @pytest.mark.asyncio
    async def test_returns_decisions_in_order(self) -> None:
        decisions = [
            AgentDecision(tool_name="test.echo", arguments={"message": "first"}),
            AgentDecision(final=FinalResult(summary="done")),
        ]
        client = FakeModelClient(decisions)
        r1 = await client.next_action("prompt", [])
        r2 = await client.next_action("prompt", [])
        assert r1.tool_name == "test.echo"
        assert r1.arguments == {"message": "first"}
        assert r2.final is not None
        assert r2.final.summary == "done"
        assert client.call_count == 2

    @pytest.mark.asyncio
    async def test_exhausted_script_returns_final(self) -> None:
        client = FakeModelClient([])
        decision = await client.next_action("prompt", [])
        assert decision.is_final()


# --- AgentRuntime tests ---


class TestAgentRuntime:
    @pytest.mark.asyncio
    async def test_proof_runtime_rejects_premature_completed_final(self) -> None:
        reg = ToolRegistry()
        for spec in build_tool_catalog():
            reg.register(spec)
        runtime = AgentRuntime(
            model_client=FakeModelClient([
                AgentDecision(final=FinalResult(summary="done", status="completed")),
            ]),
            registry=reg,
            goal="migration",
            budget=RunBudget(max_steps=2, remaining_steps=2),
        )
        state = await runtime.run()
        assert state.terminal_result is not None
        assert state.terminal_result.status == "budget_exceeded"
        assert state.current_state.value == "init"

    def test_proof_runtime_requires_written_dossier_before_completed_final(self) -> None:
        reg = ToolRegistry()
        for spec in build_tool_catalog():
            reg.register(spec)
        runtime = AgentRuntime(model_client=FakeModelClient(), registry=reg, goal="migration")
        runtime.state.current_state = AgentState.DOSSIER
        final = FinalResult(summary="done", status="completed")

        assert runtime._can_accept_final(final) is False
        runtime._tool_results["report.write_pr_dossier"] = {
            "output": {"written": True}
        }
        assert runtime._can_accept_final(final) is True

    @pytest.mark.asyncio
    async def test_failed_spawn_does_not_count_as_subagent_run(self) -> None:
        reg = _make_registry()
        reg.register(
            ToolSpec(
                name="subagents.spawn_fake",
                namespace="subagents",
                input_model=NoopInput,
                output_model=SpawnOutput,
            ).with_impl(failed_spawn_impl)
        )
        runtime = AgentRuntime(
            model_client=FakeModelClient([
                AgentDecision(tool_name="subagents.spawn_fake", arguments={}),
                AgentDecision(final=FinalResult(summary="done")),
            ]),
            registry=reg,
            goal="test",
        )
        state = await runtime.run()
        assert state.subagent_count == 0

    @pytest.mark.asyncio
    async def test_tool_executes_through_registry_lookup(self) -> None:
        reg = _make_registry()
        client = FakeModelClient([
            AgentDecision(tool_name="test.echo", arguments={"message": "hello"}),
            AgentDecision(final=FinalResult(summary="done")),
        ])
        runtime = AgentRuntime(model_client=client, registry=reg, goal="test")
        state = await runtime.run()
        assert state.tool_call_count == 1
        assert state.done

    @pytest.mark.asyncio
    async def test_unknown_tool_name_raises_error(self) -> None:
        reg = _make_registry()
        client = FakeModelClient([
            AgentDecision(tool_name="nonexistent.tool", arguments={}),
            AgentDecision(final=FinalResult(summary="done")),
        ])
        runtime = AgentRuntime(model_client=client, registry=reg, goal="test")
        state = await runtime.run()
        assert state.done
        error_events = [e for e in runtime.events if e.event_type == EventType.TOOL_ERROR]
        assert len(error_events) == 1

    @pytest.mark.asyncio
    async def test_invalid_tool_args_raises_validation_error(self) -> None:
        reg = _make_registry()
        client = FakeModelClient([
            AgentDecision(tool_name="test.echo", arguments={"bad_field": 123}),
            AgentDecision(final=FinalResult(summary="done")),
        ])
        runtime = AgentRuntime(model_client=client, registry=reg, goal="test")
        state = await runtime.run()
        assert state.done
        error_events = [e for e in runtime.events if e.event_type == EventType.TOOL_ERROR]
        assert len(error_events) == 1

    @pytest.mark.asyncio
    async def test_every_tool_call_has_preceding_model_decision(self) -> None:
        reg = _make_registry()
        decisions = [
            AgentDecision(tool_name="test.noop", arguments={}),
            AgentDecision(tool_name="test.noop", arguments={}),
            AgentDecision(final=FinalResult(summary="done")),
        ]
        client = FakeModelClient(decisions)
        runtime = AgentRuntime(model_client=client, registry=reg, goal="test")
        await runtime.run()

        tool_calls = [e for e in runtime.events if e.event_type == EventType.TOOL_CALL]
        assert len(tool_calls) == 2
        # Each tool call has a decision_event_id linking to a model call
        for tc in tool_calls:
            assert isinstance(tc, ToolCallEvent)
            assert tc.decision_event_id is not None

    @pytest.mark.asyncio
    async def test_budget_limits_iterations(self) -> None:
        reg = _make_registry()
        # Script never ends, budget is 2
        client = FakeModelClient([
            AgentDecision(tool_name="test.noop", arguments={}),
            AgentDecision(tool_name="test.noop", arguments={}),
            AgentDecision(tool_name="test.noop", arguments={}),  # should not run
        ])
        budget = RunBudget(max_steps=2, remaining_steps=2)
        runtime = AgentRuntime(model_client=client, registry=reg, goal="test", budget=budget)
        state = await runtime.run()
        assert state.tool_call_count == 2
        assert state.budget.remaining_steps == 0

    @pytest.mark.asyncio
    async def test_events_recorded_in_order(self) -> None:
        reg = _make_registry()
        client = FakeModelClient([
            AgentDecision(tool_name="test.echo", arguments={"message": "x"}),
            AgentDecision(final=FinalResult(summary="ok")),
        ])
        runtime = AgentRuntime(model_client=client, registry=reg, goal="test")
        await runtime.run()

        event_types = [e.event_type for e in runtime.events]
        assert event_types[0] == EventType.RUN_STARTED
        assert event_types[-1] == EventType.RUN_COMPLETED
        assert EventType.MODEL_CALL in event_types
        assert EventType.TOOL_CALL in event_types
        assert EventType.TOOL_RESULT in event_types

    @pytest.mark.asyncio
    async def test_final_result_recorded(self) -> None:
        reg = _make_registry()
        client = FakeModelClient([
            AgentDecision(final=FinalResult(summary="all done", status="completed")),
        ])
        runtime = AgentRuntime(model_client=client, registry=reg, goal="test")
        state = await runtime.run()
        assert state.done
        assert state.terminal_result is not None
        assert state.terminal_result.summary == "all done"

    @pytest.mark.asyncio
    async def test_failing_tool_records_error_event(self) -> None:
        reg = _make_registry()
        client = FakeModelClient([
            AgentDecision(tool_name="test.fail", arguments={}),
            AgentDecision(final=FinalResult(summary="done")),
        ])
        runtime = AgentRuntime(model_client=client, registry=reg, goal="test")
        await runtime.run()
        error_events = [e for e in runtime.events if e.event_type == EventType.TOOL_ERROR]
        assert len(error_events) == 1

    @pytest.mark.asyncio
    async def test_tool_result_has_output(self) -> None:
        reg = _make_registry()
        client = FakeModelClient([
            AgentDecision(tool_name="test.echo", arguments={"message": "ping"}),
            AgentDecision(final=FinalResult(summary="done")),
        ])
        runtime = AgentRuntime(model_client=client, registry=reg, goal="test")
        await runtime.run()
        result_events = [
            e for e in runtime.events
            if e.event_type == EventType.TOOL_RESULT and e.tool_name == "test.echo"
        ]
        assert len(result_events) == 1
        assert result_events[0].result == {"output": {"echo": "ping"}}

    @pytest.mark.asyncio
    async def test_multiple_tools_in_sequence(self) -> None:
        reg = _make_registry()
        client = FakeModelClient([
            AgentDecision(tool_name="test.echo", arguments={"message": "a"}),
            AgentDecision(tool_name="test.noop", arguments={}),
            AgentDecision(tool_name="test.echo", arguments={"message": "b"}),
            AgentDecision(final=FinalResult(summary="done")),
        ])
        runtime = AgentRuntime(model_client=client, registry=reg, goal="test")
        state = await runtime.run()
        assert state.tool_call_count == 3
        tool_names = [
            e.tool_name for e in runtime.events
            if e.event_type == EventType.TOOL_CALL
        ]
        assert tool_names == ["test.echo", "test.noop", "test.echo"]
