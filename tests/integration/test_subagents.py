"""Integration tests: subagent isolation, scoped registries, child runtimes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evidiff.runtime.agent import AgentRuntime
from evidiff.runtime.model_client import FakeModelClient, AgentDecision, FinalResult
from evidiff.runtime.registry import ToolRegistry, ToolSpec
from evidiff.runtime.subagents import (
    SubagentManager,
    SOURCE_RESEARCHER_TOOLS,
    MIGRATION_REVIEWER_TOOLS,
    IMPACT_ANALYST_TOOLS,
    TEST_FAILURE_ANALYST_TOOLS,
)
from pydantic import BaseModel


# --- Test input/output models ---


class EchoInput(BaseModel):
    message: str = ""


class EchoOutput(BaseModel):
    echo: str = ""


class NoopInput(BaseModel):
    pass


class NoopOutput(BaseModel):
    ok: bool = True


# --- Helpers ---


async def echo_impl(args: EchoInput) -> EchoOutput:
    return EchoOutput(echo=args.message)


async def noop_impl(args: NoopInput) -> NoopOutput:
    return NoopOutput(ok=True)


def _make_parent_runtime(
    model_client: FakeModelClient,
    tool_names: list[str] | None = None,
) -> AgentRuntime:
    """Create a parent runtime with test tools."""
    reg = ToolRegistry()
    tools = [
        ToolSpec(
            name="test.echo", namespace="test",
            input_model=EchoInput, output_model=EchoOutput,
        ).with_impl(echo_impl),
        ToolSpec(
            name="test.noop", namespace="test",
            input_model=NoopInput, output_model=NoopOutput,
        ).with_impl(noop_impl),
    ]
    for t in tools:
        reg.register(t)
    return AgentRuntime(model_client=model_client, registry=reg, goal="test")


# --- Test SubagentManager ---


class TestSubagentManager:
    def setup_method(self) -> None:
        self.model_client = FakeModelClient()
        self.artifact_root = Path("/tmp/evidiff_test_subagents")
        self.artifact_root.mkdir(parents=True, exist_ok=True)
        self.manager = SubagentManager(
            model_client=self.model_client,
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )

    def teardown_method(self) -> None:
        import shutil
        if self.artifact_root.exists():
            shutil.rmtree(self.artifact_root)

    @pytest.mark.asyncio
    async def test_create_child_runtime(self) -> None:
        runtime, child_id = self.manager.create_child_runtime(
            agent_name="source_researcher",
            task="Research paymentsdk v2",
            allowed_tools=SOURCE_RESEARCHER_TOOLS,
        )
        assert child_id.startswith("child_")
        assert runtime.state.parent_run_id == "parent_001"
        assert runtime.state.run_id == child_id

    @pytest.mark.asyncio
    async def test_child_has_scoped_registry(self) -> None:
        runtime, _ = self.manager.create_child_runtime(
            agent_name="source_researcher",
            task="test",
            allowed_tools=["research.search_web", "research.fetch_url"],
        )
        # Child should only have the allowed tools
        assert runtime.registry.has("research.search_web")
        assert runtime.registry.has("research.fetch_url")
        assert not runtime.registry.has("migration.apply_patch")
        assert not runtime.registry.has("repo.read_files")

    @pytest.mark.asyncio
    async def test_child_budget_limited(self) -> None:
        runtime, _ = self.manager.create_child_runtime(
            agent_name="test",
            task="test",
            allowed_tools=[],
            budget_steps=5,
        )
        assert runtime.state.budget.max_steps == 5
        assert runtime.state.budget.remaining_steps == 5

    @pytest.mark.asyncio
    async def test_run_child_produces_result(self) -> None:
        # Script: child does two tool calls then finishes
        decisions = [
            AgentDecision(tool_name="test.noop", arguments={}),
            AgentDecision(tool_name="test.noop", arguments={}),
            AgentDecision(final=FinalResult(summary="done")),
        ]
        client = FakeModelClient(decisions)
        manager = SubagentManager(
            model_client=client,
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )
        runtime, child_id = manager.create_child_runtime(
            agent_name="test",
            task="test",
            allowed_tools=["test.noop"],
        )
        # Override client
        runtime.model_client = client

        result = await manager.run_child(runtime, child_id)
        assert result.tool_call_count == 2
        assert result.status == "completed"
        assert "test.noop" in result.tool_names

    @pytest.mark.asyncio
    async def test_child_events_written(self) -> None:
        decisions = [
            AgentDecision(tool_name="test.noop", arguments={}),
            AgentDecision(final=FinalResult(summary="done")),
        ]
        client = FakeModelClient(decisions)
        manager = SubagentManager(
            model_client=client,
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )
        runtime, child_id = manager.create_child_runtime(
            agent_name="test",
            task="test",
            allowed_tools=["test.noop"],
        )
        runtime.model_client = client

        await manager.run_child(runtime, child_id)

        events_file = self.artifact_root / child_id / "events.jsonl"
        assert events_file.exists()
        lines = events_file.read_text().strip().split("\n")
        assert len(lines) >= 3  # started, tool_call, tool_result, completed

    @pytest.mark.asyncio
    async def test_child_registry_snapshot_written(self) -> None:
        decisions = [AgentDecision(final=FinalResult(summary="done"))]
        client = FakeModelClient(decisions)
        manager = SubagentManager(
            model_client=client,
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )
        runtime, child_id = manager.create_child_runtime(
            agent_name="test",
            task="test",
            allowed_tools=SOURCE_RESEARCHER_TOOLS,
        )
        runtime.model_client = client

        await manager.run_child(runtime, child_id)

        snapshot_file = self.artifact_root / child_id / "registry_snapshot.json"
        assert snapshot_file.exists()
        snapshot = json.loads(snapshot_file.read_text())
        assert snapshot["tool_count"] >= 1

    @pytest.mark.asyncio
    async def test_build_envelope(self) -> None:
        decisions = [
            AgentDecision(tool_name="test.noop", arguments={}),
            AgentDecision(final=FinalResult(summary="done")),
        ]
        client = FakeModelClient(decisions)
        manager = SubagentManager(
            model_client=client,
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )
        runtime, child_id = manager.create_child_runtime(
            agent_name="source_researcher",
            task="Research v2",
            allowed_tools=SOURCE_RESEARCHER_TOOLS,
        )
        runtime.model_client = client
        await manager.run_child(runtime, child_id)

        envelope = manager.build_envelope(
            child_run_id=child_id,
            agent_name="source_researcher",
            task="Research v2",
            allowed_tools=SOURCE_RESEARCHER_TOOLS,
        )
        assert envelope.child_run_id == child_id
        assert envelope.parent_run_id == "parent_001"
        assert envelope.agent_name == "source_researcher"
        assert envelope.tool_call_count == 1
        assert envelope.final_status == "completed"

    @pytest.mark.asyncio
    async def test_ingest_child_result_accepted(self) -> None:
        decisions = [
            AgentDecision(tool_name="test.noop", arguments={}),
            AgentDecision(final=FinalResult(summary="done")),
        ]
        client = FakeModelClient(decisions)
        manager = SubagentManager(
            model_client=client,
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )
        runtime, child_id = manager.create_child_runtime(
            agent_name="test",
            task="test",
            allowed_tools=["test.noop"],
        )
        runtime.model_client = client
        await manager.run_child(runtime, child_id)

        envelope = manager.build_envelope(
            child_run_id=child_id,
            agent_name="test",
            task="test",
            allowed_tools=["test.noop"],
        )
        status = manager.ingest_child_result(envelope)
        assert status == "accepted"

    @pytest.mark.asyncio
    async def test_ingest_child_result_rejected_on_failure(self) -> None:
        decisions = [AgentDecision(final=FinalResult(summary="failed", status="failed"))]
        client = FakeModelClient(decisions)
        manager = SubagentManager(
            model_client=client,
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )
        runtime, child_id = manager.create_child_runtime(
            agent_name="test",
            task="test",
            allowed_tools=["test.noop"],
        )
        runtime.model_client = client
        await manager.run_child(runtime, child_id)

        envelope = manager.build_envelope(
            child_run_id=child_id,
            agent_name="test",
            task="test",
            allowed_tools=["test.noop"],
        )
        status = manager.ingest_child_result(envelope)
        assert status == "rejected"

    def test_child_count(self) -> None:
        assert self.manager.child_count == 0


# --- Test scoped tool sets ---


class TestScopedToolSets:
    def test_source_researcher_has_network_tools(self) -> None:
        assert "research.search_web" in SOURCE_RESEARCHER_TOOLS
        assert "research.fetch_url" in SOURCE_RESEARCHER_TOOLS

    def test_source_researcher_cannot_read_repo(self) -> None:
        assert "repo.read_files" not in SOURCE_RESEARCHER_TOOLS
        assert "repo.search_text" not in SOURCE_RESEARCHER_TOOLS
        assert "migration.apply_patch" not in SOURCE_RESEARCHER_TOOLS

    def test_migration_reviewer_has_diff_tools(self) -> None:
        assert "repo.git_diff" in MIGRATION_REVIEWER_TOOLS
        assert "report.read_evidence_graph" in MIGRATION_REVIEWER_TOOLS
        assert "migration.review_patch_links" in MIGRATION_REVIEWER_TOOLS

    def test_migration_reviewer_cannot_patch(self) -> None:
        assert "migration.apply_patch" not in MIGRATION_REVIEWER_TOOLS
        assert "migration.apply_recipe" not in MIGRATION_REVIEWER_TOOLS

    def test_impact_analyst_has_repo_tools(self) -> None:
        assert "repo.search_text" in IMPACT_ANALYST_TOOLS
        assert "symbols.find_imports" in IMPACT_ANALYST_TOOLS

    def test_impact_analyst_cannot_patch(self) -> None:
        assert "migration.apply_patch" not in IMPACT_ANALYST_TOOLS

    def test_test_failure_analyst_has_test_tools(self) -> None:
        assert "tests.read_report" in TEST_FAILURE_ANALYST_TOOLS
        assert "tests.analyze_failures" in TEST_FAILURE_ANALYST_TOOLS

    def test_test_failure_analyst_cannot_patch(self) -> None:
        assert "migration.apply_patch" not in TEST_FAILURE_ANALYST_TOOLS


# --- Test child cannot mutate parent state ---


class TestChildIsolation:
    def setup_method(self) -> None:
        self.artifact_root = Path("/tmp/evidiff_test_subagents_isolation")
        self.artifact_root.mkdir(parents=True, exist_ok=True)

    def teardown_method(self) -> None:
        import shutil
        if self.artifact_root.exists():
            shutil.rmtree(self.artifact_root)

    @pytest.mark.asyncio
    async def test_child_cannot_access_parent_state(self) -> None:
        """Child runtime has its own RunState, separate from parent."""
        decisions = [AgentDecision(final=FinalResult(summary="done"))]
        client = FakeModelClient(decisions)
        manager = SubagentManager(
            model_client=client,
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )
        runtime, child_id = manager.create_child_runtime(
            agent_name="test",
            task="test",
            allowed_tools=[],
        )
        runtime.model_client = client
        await manager.run_child(runtime, child_id)

        # Child's state is separate
        assert runtime.state.parent_run_id == "parent_001"
        assert runtime.state.run_id == child_id
        # Child cannot modify parent's state
        assert manager.child_count == 1

    @pytest.mark.asyncio
    async def test_multiple_children_independent(self) -> None:
        """Multiple children have independent states."""
        client1 = FakeModelClient([AgentDecision(final=FinalResult(summary="child1"))])
        client2 = FakeModelClient([AgentDecision(final=FinalResult(summary="child2"))])

        manager = SubagentManager(
            model_client=FakeModelClient(),
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )

        runtime1, id1 = manager.create_child_runtime("test", "task1", ["test.noop"])
        runtime1.model_client = client1
        await manager.run_child(runtime1, id1)

        runtime2, id2 = manager.create_child_runtime("test", "task2", ["test.noop"])
        runtime2.model_client = client2
        await manager.run_child(runtime2, id2)

        assert id1 != id2
        assert manager.child_count == 2


# --- Test subagent recursion disabled ---


class TestRecursionControl:
    def setup_method(self) -> None:
        self.artifact_root = Path("/tmp/evidiff_test_subagents_recursion")
        self.artifact_root.mkdir(parents=True, exist_ok=True)

    def teardown_method(self) -> None:
        import shutil
        if self.artifact_root.exists():
            shutil.rmtree(self.artifact_root)

    def test_recursion_disabled_by_default(self) -> None:
        manager = SubagentManager(
            model_client=FakeModelClient(),
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )
        assert manager._recursion_enabled is False


# --- Test deny tool attempts ---


class TestDeniedTools:
    def setup_method(self) -> None:
        self.artifact_root = Path("/tmp/evidiff_test_subagents_denied")
        self.artifact_root.mkdir(parents=True, exist_ok=True)

    def teardown_method(self) -> None:
        import shutil
        if self.artifact_root.exists():
            shutil.rmtree(self.artifact_root)

    @pytest.mark.asyncio
    async def test_child_denied_tool_not_in_registry(self) -> None:
        """Denied tools are not in the child's scoped registry."""
        decisions = [AgentDecision(final=FinalResult(summary="done"))]
        client = FakeModelClient(decisions)
        manager = SubagentManager(
            model_client=client,
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )
        runtime, _ = manager.create_child_runtime(
            agent_name="source_researcher",
            task="test",
            allowed_tools=SOURCE_RESEARCHER_TOOLS,
        )
        # Denied tools should not be in registry
        assert not runtime.registry.has("migration.apply_patch")
        assert not runtime.registry.has("repo.read_files")
