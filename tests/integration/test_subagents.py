"""Integration tests: subagent isolation, scoped registries, child runtimes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evidiff.runtime.agent import AgentRuntime
from evidiff.runtime.errors import SubagentFailedError, ToolNotFoundError
from evidiff.runtime.model_client import FakeModelClient, AgentDecision, FinalResult
from evidiff.runtime.registry import ToolRegistry, ToolSpec
from evidiff.runtime.subagents import (
    SubagentEnvelope,
    SubagentManager,
    SubagentResultPayload,
    SOURCE_RESEARCHER_TOOLS,
    MIGRATION_REVIEWER_TOOLS,
    IMPACT_ANALYST_TOOLS,
    TEST_FAILURE_ANALYST_TOOLS,
)
from evidiff.tools.subagents import (
    SpawnMigrationReviewerInput,
    SpawnMigrationReviewerOutput,
    SpawnSourceResearcherInput,
    spawn_migration_reviewer,
    spawn_source_researcher,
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

SAFE_CHILD_TOOL = "research.dedupe_sources"


def _review_recipe(*, complete: bool) -> dict:
    """Build a reviewer input with or without a complete evidence-link plan."""
    return {
        "hunk_plans": [
            {
                "id": "hunk_1",
                "file_path": "app/payments.py",
                "usage_match_ids": ["usage_1"] if complete else [],
                "migration_rule_ids": ["rule_1"] if complete else [],
                "source_claim_ids": ["claim_1"] if complete else [],
                "source_card_ids": ["source_1"] if complete else [],
                "edit": (
                    {
                        "operation": "replace_exact",
                        "old_text": "charge(",
                        "new_text": "client.charges.create(",
                        "expected_occurrences": 1,
                    }
                    if complete
                    else None
                ),
                "strategy": "mechanical_replace",
                "rationale": "Review evidence links",
            }
        ]
    }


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

    def test_child_rejects_unknown_allowlisted_tool(self) -> None:
        existing_paths = set(self.artifact_root.iterdir())
        with pytest.raises(ToolNotFoundError, match="unknown.tool"):
            self.manager.create_child_runtime(
                agent_name="source_researcher",
                task="test",
                allowed_tools=["unknown.tool"],
            )
        assert set(self.artifact_root.iterdir()) == existing_paths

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
            AgentDecision(tool_name=SAFE_CHILD_TOOL, arguments={}),
            AgentDecision(tool_name=SAFE_CHILD_TOOL, arguments={}),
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
            allowed_tools=[SAFE_CHILD_TOOL],
        )
        # Override client
        runtime.model_client = client

        result = await manager.run_child(runtime, child_id)
        assert result.tool_call_count == 2
        assert result.status == "completed"
        assert SAFE_CHILD_TOOL in result.tool_names
        assert result.scope_violations == []

    @pytest.mark.asyncio
    async def test_child_result_artifact_is_structured_and_resolves(self) -> None:
        client = FakeModelClient(
            [
                AgentDecision(tool_name=SAFE_CHILD_TOOL, arguments={}),
                AgentDecision(final=FinalResult(summary="structured result")),
            ]
        )
        manager = SubagentManager(
            model_client=client,
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )
        runtime, child_id = manager.create_child_runtime(
            agent_name="source_researcher",
            task="Research v2",
            allowed_tools=SOURCE_RESEARCHER_TOOLS,
            input_artifact_ids=["upstream_corpus_1"],
        )
        runtime.model_client = client

        result = await manager.run_child(runtime, child_id)
        result_path = manager.resolve_result_artifact(result.result_artifact_id)
        persisted = manager.read_result_artifact(result.result_artifact_id)

        assert result_path.name == "result.json"
        assert persisted.model_dump(mode="json") == result.model_dump(mode="json")
        assert persisted.payload.summary == "structured result"
        assert persisted.payload.tool_executions[0].tool_name == SAFE_CHILD_TOOL
        assert persisted.input_artifact_ids == ["upstream_corpus_1"]
        manifest = manager.artifact_store.get_manifest().artifacts[result.result_artifact_id]
        assert manifest.parent_artifact_ids == ["upstream_corpus_1"]

    @pytest.mark.asyncio
    async def test_child_events_written(self) -> None:
        decisions = [
            AgentDecision(tool_name=SAFE_CHILD_TOOL, arguments={}),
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
            allowed_tools=[SAFE_CHILD_TOOL],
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
            AgentDecision(tool_name=SAFE_CHILD_TOOL, arguments={}),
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
        assert manager.resolve_result_artifact(envelope.result_artifact_id).name == "result.json"

    @pytest.mark.asyncio
    async def test_ingest_child_result_accepted(self) -> None:
        decisions = [
            AgentDecision(tool_name=SAFE_CHILD_TOOL, arguments={}),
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
            allowed_tools=[SAFE_CHILD_TOOL],
        )
        runtime.model_client = client
        await manager.run_child(runtime, child_id)

        envelope = manager.build_envelope(
            child_run_id=child_id,
            agent_name="test",
            task="test",
            allowed_tools=[SAFE_CHILD_TOOL],
        )
        status = manager.ingest_child_result(envelope)
        assert status == "accepted"
        spoofed = envelope.model_copy(update={"result_summary": "spoofed"})
        assert manager.ingest_child_result(spoofed) == "rejected"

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
            allowed_tools=[SAFE_CHILD_TOOL],
        )
        runtime.model_client = client
        await manager.run_child(runtime, child_id)

        envelope = manager.build_envelope(
            child_run_id=child_id,
            agent_name="test",
            task="test",
            allowed_tools=[SAFE_CHILD_TOOL],
        )
        status = manager.ingest_child_result(envelope)
        assert status == "rejected"

    def test_child_count(self) -> None:
        assert self.manager.child_count == 0

    @pytest.mark.asyncio
    async def test_build_envelope_rejects_missing_result_artifact(self) -> None:
        client = FakeModelClient([AgentDecision(final=FinalResult(summary="done"))])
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
        result = await manager.run_child(runtime, child_id)
        manager.resolve_result_artifact(result.result_artifact_id).unlink()

        with pytest.raises(SubagentFailedError, match="does not resolve"):
            manager.build_envelope(
                child_run_id=child_id,
                agent_name="test",
                task="test",
                allowed_tools=[],
            )

    @pytest.mark.asyncio
    async def test_build_envelope_rejects_spoofed_scope_metadata(self) -> None:
        client = FakeModelClient([AgentDecision(final=FinalResult(summary="done"))])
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

        with pytest.raises(SubagentFailedError, match="scoped registry metadata mismatch"):
            manager.build_envelope(
                child_run_id=child_id,
                agent_name="source_researcher",
                task="Research v2",
                allowed_tools=[*SOURCE_RESEARCHER_TOOLS, "migration.apply_patch"],
            )


class TestTypedSubagentToolOutputs:
    @pytest.mark.asyncio
    async def test_source_researcher_returns_typed_envelope_and_payload(
        self, tmp_path: Path
    ) -> None:
        manager = SubagentManager(
            model_client=FakeModelClient(),
            parent_run_id="parent_001",
            artifact_root=tmp_path,
            child_decision_factory=lambda _agent, _task: [
                AgentDecision(tool_name=SAFE_CHILD_TOOL, arguments={}),
                AgentDecision(final=FinalResult(summary="research complete")),
            ],
        )

        output = await spawn_source_researcher(
            SpawnSourceResearcherInput(task="Research v2"),
            manager,
        )

        assert isinstance(output.envelope, SubagentEnvelope)
        assert isinstance(output.result, SubagentResultPayload)
        assert output.envelope.result_artifact_id
        assert manager.resolve_result_artifact(output.envelope.result_artifact_id).name == "result.json"

    @pytest.mark.asyncio
    async def test_missing_manager_returns_typed_error(self) -> None:
        output = await spawn_source_researcher(SpawnSourceResearcherInput(task="test"))

        assert output.status == "error"
        assert output.envelope is None
        assert output.result is None
        assert output.error == "SubagentManager not initialized"

    @pytest.mark.asyncio
    async def test_migration_reviewer_returns_verdict_from_actual_child_output(
        self, tmp_path: Path
    ) -> None:
        manager = SubagentManager(
            model_client=FakeModelClient(),
            parent_run_id="parent_001",
            artifact_root=tmp_path,
            child_decision_factory=lambda _agent, _task: [
                AgentDecision(
                    tool_name="migration.review_patch_links",
                    arguments={
                        "recipe": _review_recipe(complete=True),
                        "verification_report": {"passed": True},
                    },
                ),
                AgentDecision(final=FinalResult(summary="review complete")),
            ],
        )

        output = await spawn_migration_reviewer(
            SpawnMigrationReviewerInput(
                task="Review migration evidence",
                input_artifact_ids=["patch_1", "evidence_graph_1"],
            ),
            manager,
        )

        assert isinstance(output, SpawnMigrationReviewerOutput)
        assert output.review_verdict is not None
        assert output.review_verdict.recommendation == "accept"
        assert output.review_verdict.risk_category == "low"
        assert output.result is not None
        review_execution = output.result.tool_executions[0]
        assert review_execution.tool_name == "migration.review_patch_links"
        assert review_execution.output is not None
        assert review_execution.output["complete"] is True
        assert review_execution.output["missing_links"] == []
        assert review_execution.output["coverage"] == 1.0
        assert review_execution.output["verdict"]["recommendation"] == "accept"

    @pytest.mark.asyncio
    async def test_migration_reviewer_rejects_when_actual_review_finds_gaps(
        self, tmp_path: Path
    ) -> None:
        manager = SubagentManager(
            model_client=FakeModelClient(),
            parent_run_id="parent_001",
            artifact_root=tmp_path,
            child_decision_factory=lambda _agent, _task: [
                AgentDecision(
                    tool_name="migration.review_patch_links",
                    arguments={"recipe": _review_recipe(complete=False)},
                ),
                AgentDecision(final=FinalResult(summary="review complete")),
            ],
        )

        output = await spawn_migration_reviewer(
            SpawnMigrationReviewerInput(task="Review incomplete migration"),
            manager,
        )

        assert output.review_verdict is not None
        assert output.review_verdict.recommendation == "reject"
        assert output.review_verdict.risk_category == "blocked"
        assert output.review_verdict.missing_evidence

    @pytest.mark.asyncio
    async def test_malformed_reviewer_output_becomes_typed_rejection_artifact(
        self, tmp_path: Path
    ) -> None:
        decisions = [
            AgentDecision(
                tool_name="migration.review_patch_links",
                arguments={"recipe": _review_recipe(complete=True)},
            ),
            AgentDecision(final=FinalResult(summary="review complete")),
        ]
        manager = SubagentManager(
            model_client=FakeModelClient(decisions),
            parent_run_id="parent_001",
            artifact_root=tmp_path,
        )
        runtime, child_id = manager.create_child_runtime(
            agent_name="migration_reviewer",
            task="Review malformed result",
            allowed_tools=MIGRATION_REVIEWER_TOOLS,
        )
        runtime.model_client = FakeModelClient(decisions)

        async def malformed_review(_args):
            return {"verdict": {"recommendation": "not-valid"}}

        runtime.registry.get("migration.review_patch_links")._impl = malformed_review
        result = await manager.run_child(runtime, child_id)

        verdict = result.payload.migration_review_verdict
        assert verdict is not None
        assert verdict.recommendation == "reject"
        assert verdict.missing_evidence == ["migration review verdict is malformed"]
        assert manager.resolve_result_artifact(result.result_artifact_id).name == "result.json"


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

        runtime1, id1 = manager.create_child_runtime("test", "task1", [SAFE_CHILD_TOOL])
        runtime1.model_client = client1
        await manager.run_child(runtime1, id1)

        runtime2, id2 = manager.create_child_runtime("test", "task2", [SAFE_CHILD_TOOL])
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

    @pytest.mark.asyncio
    async def test_unauthorized_tool_attempt_fails_but_writes_result_artifact(self) -> None:
        """A child cannot hide a scoped-registry violation behind completed status."""
        decisions = [
            AgentDecision(
                tool_name="migration.apply_patch",
                arguments={"repo_root": ".", "file_path": "forbidden.py"},
            ),
            AgentDecision(final=FinalResult(summary="pretend success")),
        ]
        client = FakeModelClient(decisions)
        manager = SubagentManager(
            model_client=client,
            parent_run_id="parent_001",
            artifact_root=self.artifact_root,
        )
        runtime, child_id = manager.create_child_runtime(
            agent_name="source_researcher",
            task="test scope enforcement",
            allowed_tools=SOURCE_RESEARCHER_TOOLS,
        )
        runtime.model_client = client

        result = await manager.run_child(runtime, child_id)
        envelope = manager.build_envelope(
            child_run_id=child_id,
            agent_name="source_researcher",
            task="test scope enforcement",
            allowed_tools=SOURCE_RESEARCHER_TOOLS,
        )

        assert result.status == "failed"
        assert result.scope_violations == ["migration.apply_patch"]
        assert result.payload.tool_executions[0].succeeded is False
        assert manager.resolve_result_artifact(result.result_artifact_id).name == "result.json"
        assert envelope.final_status == "failed"
        assert manager.ingest_child_result(envelope) == "rejected"
