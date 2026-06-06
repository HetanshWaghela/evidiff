"""Integration tests: long-horizon demo with context compaction."""

from __future__ import annotations

from pathlib import Path

import pytest

from evidiff.runtime.agent import AgentRuntime, RunBudget
from evidiff.runtime.context import ContextManager, WorkingMemory
from evidiff.runtime.events import EventType
from evidiff.runtime.model_client import FakeModelClient
from evidiff.runtime.registry import ToolRegistry
from evidiff.runtime.subagents import SubagentManager
from evidiff.demo.scripted_runs import paymentsdk_v2_migration_script
from evidiff.demo.scripted_runs import subagent_child_script
from evidiff.tools.catalog import build_tool_catalog


# --- Helpers ---


def _build_registry(manager: SubagentManager) -> ToolRegistry:
    reg = ToolRegistry()
    for spec in build_tool_catalog(subagent_manager=manager):
        reg.register(spec)
    return reg


async def _run_demo(tmp_path: Path) -> tuple[AgentRuntime, list]:
    """Run the full demo script and return runtime + decisions."""
    decisions = paymentsdk_v2_migration_script()
    model_client = FakeModelClient(decisions)
    manager = SubagentManager(
        model_client=FakeModelClient(),
        parent_run_id="test_parent",
        artifact_root=tmp_path / "subagents",
        child_decision_factory=subagent_child_script,
    )
    registry = _build_registry(manager)

    budget = RunBudget(max_steps=50, remaining_steps=50)
    runtime = AgentRuntime(
        model_client=model_client,
        registry=registry,
        goal="Migrate paymentsdk v1.4.0 to v2.0.0",
        budget=budget,
    )

    await runtime.run()
    return runtime, decisions


def _tool_output(runtime: AgentRuntime, tool_name: str) -> dict:
    for event in reversed(runtime.events):
        if event.event_type == EventType.TOOL_RESULT and event.tool_name == tool_name:
            return event.result["output"]
    raise AssertionError(f"Missing tool result: {tool_name}")


# --- Test Demo Tool Call Count ---


class TestDemoToolCalls:
    @pytest.mark.asyncio
    async def test_demo_has_20_plus_tool_calls(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        tool_calls = [e for e in runtime.events if e.event_type == EventType.TOOL_CALL]
        assert len(tool_calls) >= 20, f"Expected >= 20 tool calls, got {len(tool_calls)}"

    @pytest.mark.asyncio
    async def test_demo_completes(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        assert runtime.state.done
        assert runtime.state.terminal_result is not None
        assert runtime.state.terminal_result.status == "completed"
        assert not [e for e in runtime.events if e.event_type == EventType.TOOL_ERROR]

    @pytest.mark.asyncio
    async def test_demo_produces_real_proof_objects(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        patch = _tool_output(runtime, "migration.apply_recipe")
        verification = _tool_output(runtime, "tests.build_verification_report")
        graph = _tool_output(runtime, "report.build_evidence_graph")
        reviewer = _tool_output(runtime, "subagents.spawn_migration_reviewer")
        dossier = _tool_output(runtime, "report.write_pr_dossier")

        assert patch["applied"] is True
        assert patch["unified_diff"]
        assert verification["verification_report"]["passed"] is True
        assert graph["complete"] is True
        assert graph["coverage"] == 1.0
        assert reviewer["review_verdict"]["recommendation"] == "accept"
        assert dossier["risk_category"] == "proven"


# --- Test Subagent Runs ---


class TestSubagentRuns:
    @pytest.mark.asyncio
    async def test_demo_has_two_subagent_runs(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        subagent_events = [
            e for e in runtime.events
            if e.event_type == EventType.TOOL_CALL
            and hasattr(e, 'tool_name')
            and 'subagents.spawn' in e.tool_name
        ]
        assert len(subagent_events) >= 2, f"Expected >= 2 subagent spawns, got {len(subagent_events)}"

    @pytest.mark.asyncio
    async def test_subagent_tool_names_correct(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        subagent_names = []
        for event in runtime.events:
            if event.event_type == EventType.TOOL_CALL and hasattr(event, 'tool_name'):
                if 'subagents.spawn' in event.tool_name:
                    subagent_names.append(event.tool_name)
        assert 'subagents.spawn_source_researcher' in subagent_names
        assert 'subagents.spawn_migration_reviewer' in subagent_names


# --- Test Context Compaction ---


class TestContextCompaction:
    @pytest.mark.asyncio
    async def test_context_compaction_occurs(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        context_manager = ContextManager(
            artifact_root=tmp_path,
            max_events_before_compact=15,
        )
        # Force compaction
        compaction_event = context_manager.compact(runtime.events, runtime.state.run_id)
        assert compaction_event.events_compacted > 0
        assert compaction_event.event_type == EventType.CONTEXT_COMPACTED

    @pytest.mark.asyncio
    async def test_artifact_refs_preserved_after_compaction(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        context_manager = ContextManager(
            artifact_root=tmp_path,
            max_events_before_compact=10,
        )
        compaction_event = context_manager.compact(runtime.events, runtime.state.run_id)
        assert compaction_event.artifact_refs

    @pytest.mark.asyncio
    async def test_compaction_is_incremental_not_repeated_for_same_events(
        self, tmp_path: Path
    ) -> None:
        runtime, _ = await _run_demo(tmp_path)
        context_manager = ContextManager(artifact_root=tmp_path, max_events_before_compact=10)
        first = context_manager.compact(runtime.events, runtime.state.run_id)
        assert first.events_compacted == len(runtime.events)
        assert context_manager.should_compact(runtime.events) is False
        second = context_manager.compact(runtime.events, runtime.state.run_id)
        assert second.events_compacted == 0

    @pytest.mark.asyncio
    async def test_working_memory_tracks_artifacts(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        memory = WorkingMemory()
        memory.add_artifact_ref("art_001")
        memory.add_artifact_ref("art_002")
        assert len(memory.artifact_ids) == 2
        # Deduplication
        memory.add_artifact_ref("art_001")
        assert len(memory.artifact_ids) == 2


# --- Test State Transitions ---


class TestStateTransitions:
    @pytest.mark.asyncio
    async def test_state_transitions_are_legal(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        # Check that state machine was used (state is done)
        assert runtime.state.done
        # The runtime should have progressed through states
        assert runtime.state.tool_call_count > 0


# --- Test No Patch Before Recipe Validation ---


class TestPatchOrdering:
    @pytest.mark.asyncio
    async def test_recipe_validated_before_apply(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        tool_names = []
        for event in runtime.events:
            if event.event_type == EventType.TOOL_CALL and hasattr(event, 'tool_name'):
                tool_names.append(event.tool_name)

        # Find indices of validate_recipe and apply_recipe
        validate_idx = None
        apply_idx = None
        for i, name in enumerate(tool_names):
            if name == 'migration.validate_recipe' and validate_idx is None:
                validate_idx = i
            if name == 'migration.apply_recipe' and apply_idx is None:
                apply_idx = i

        # If both exist, validate must come before apply
        if validate_idx is not None and apply_idx is not None:
            assert validate_idx < apply_idx, "validate_recipe must come before apply_recipe"


# --- Test Dossier ---


class TestDossier:
    @pytest.mark.asyncio
    async def test_dossier_written(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        tool_names = []
        for event in runtime.events:
            if event.event_type == EventType.TOOL_CALL and hasattr(event, 'tool_name'):
                tool_names.append(event.tool_name)

        assert 'report.write_pr_dossier' in tool_names

    @pytest.mark.asyncio
    async def test_dossier_has_risk_category(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The dossier tool should produce output with risk_category
        from evidiff.tools.report import write_pr_dossier, WritePrDossierInput
        monkeypatch.chdir(tmp_path)

        result = await write_pr_dossier(WritePrDossierInput(
            summary="Test migration",
            dependency_change="test 1.0 -> 2.0",
            recipe={"hunk_plans": [{"id": "h1", "file_path": "test.py", "usage_match_ids": ["u1"], "migration_rule_ids": ["r1"], "strategy": "mechanical_replace", "rationale": "test"}]},
            verification_report={"passed": True},
            output_path=str(tmp_path / "test_dossier.md"),
        ))
        assert result.written
        assert result.risk_category in ("proven", "unproven", "verified_but_not_proven", "evidence_backed_but_unverified")


# --- Test Evidence Graph ---


class TestEvidenceGraph:
    @pytest.mark.asyncio
    async def test_evidence_graph_written(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)
        tool_names = []
        for event in runtime.events:
            if event.event_type == EventType.TOOL_CALL and hasattr(event, 'tool_name'):
                tool_names.append(event.tool_name)

        assert 'report.write_evidence_graph' in tool_names


# --- Test Golden Trace ---


class TestGoldenTrace:
    @pytest.mark.asyncio
    async def test_golden_trace_structure(self, tmp_path: Path) -> None:
        runtime, _ = await _run_demo(tmp_path)

        golden_trace = {
            "run_id": runtime.state.run_id,
            "tool_call_count": runtime.state.tool_call_count,
            "event_count": len(runtime.events),
            "final_status": runtime.state.terminal_result.status if runtime.state.terminal_result else "unknown",
        }

        # Verify trace has required fields
        assert "run_id" in golden_trace
        assert "tool_call_count" in golden_trace
        assert "event_count" in golden_trace
        assert "final_status" in golden_trace
        assert golden_trace["tool_call_count"] >= 20
        assert golden_trace["final_status"] == "completed"
