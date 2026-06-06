"""Subagent orchestration: child runtimes, scoped registries, structured results."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

from evidiff.runtime.agent import AgentRuntime, RunBudget
from evidiff.runtime.events import (
    EventType,
)
from evidiff.runtime.model_client import AgentDecision, FakeModelClient, ModelClient
from evidiff.runtime.registry import ToolRegistry, ToolSpec


class SubagentEnvelope(BaseModel):
    """Envelope for subagent results passed back to parent."""

    child_run_id: str
    parent_run_id: str
    agent_name: str
    task: str
    allowed_tools: list[str] = Field(default_factory=list)
    denied_tools: list[str] = Field(default_factory=list)
    input_artifact_ids: list[str] = Field(default_factory=list)
    result_artifact_id: str = ""
    tool_call_count: int = 0
    final_status: Literal["completed", "blocked", "failed", "budget_exceeded"] = "completed"
    result_summary: str = ""
    events_file: str = ""


class ChildRunResult(BaseModel):
    """Result from a child runtime run."""

    run_id: str
    parent_run_id: str
    status: str = "completed"
    tool_call_count: int = 0
    tool_names: list[str] = Field(default_factory=list)
    events: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


class SubagentManager:
    """Manages subagent creation and execution.

    Rules:
    - Parent passes artifacts, not raw long context.
    - Child receives a registry snapshot.
    - Child cannot mutate parent RunState directly.
    - Parent ingests child result through a typed tool output.
    - Child recursion is disabled by default.
    """

    def __init__(
        self,
        model_client: ModelClient,
        parent_run_id: str,
        artifact_root: Path,
        child_decision_factory: Callable[[str, str], list[AgentDecision]] | None = None,
    ) -> None:
        self.model_client = model_client
        self.parent_run_id = parent_run_id
        self.artifact_root = artifact_root
        self.child_decision_factory = child_decision_factory
        self._children: dict[str, ChildRunResult] = {}
        self._recursion_enabled = False

    def create_child_runtime(
        self,
        agent_name: str,
        task: str,
        allowed_tools: list[str],
        input_artifact_ids: list[str] | None = None,
        budget_steps: int = 30,
    ) -> tuple[AgentRuntime, str]:
        """Create a child runtime with scoped registry and budget.

        Returns (runtime, child_run_id).
        """
        child_run_id = f"child_{uuid.uuid4().hex[:12]}"

        # Create child artifact directory
        child_artifact_dir = self.artifact_root / child_run_id
        child_artifact_dir.mkdir(parents=True, exist_ok=True)

        # Build scoped registry
        child_registry = self._build_scoped_registry(allowed_tools)

        child_model_client = self.model_client
        if self.child_decision_factory is not None:
            child_model_client = FakeModelClient(
                self.child_decision_factory(agent_name, task)
            )

        # Create child runtime
        budget = RunBudget(max_steps=budget_steps, remaining_steps=budget_steps)
        runtime = AgentRuntime(
            model_client=child_model_client,
            registry=child_registry,
            goal=task,
            budget=budget,
        )
        # Override run_id and parent_run_id
        runtime.state.run_id = child_run_id
        runtime.state.parent_run_id = self.parent_run_id

        return runtime, child_run_id

    def _build_scoped_registry(self, allowed_tools: list[str]) -> ToolRegistry:
        """Build a registry containing only allowed tools."""
        from evidiff.tools.catalog import build_tool_catalog

        full_catalog = build_tool_catalog()
        scoped = ToolRegistry()

        for spec in full_catalog:
            if spec.name in allowed_tools:
                # Create a copy without implementation (child uses its own)
                scoped_spec = ToolSpec(
                    name=spec.name,
                    namespace=spec.namespace,
                    version=spec.version,
                    description=spec.description,
                    input_model=spec.input_model,
                    output_model=spec.output_model,
                    side_effect=spec.side_effect,
                    risk_level=spec.risk_level,
                    idempotency=spec.idempotency,
                    visible_in_states=spec.visible_in_states,
                )
                if spec._impl is not None:
                    scoped_spec = scoped_spec.with_impl(spec._impl)
                scoped.register(scoped_spec)

        return scoped

    async def run_child(
        self,
        runtime: AgentRuntime,
        child_run_id: str,
    ) -> ChildRunResult:
        """Run a child runtime and capture results."""
        state = await runtime.run()

        # Collect tool names from events
        tool_names = []
        for event in runtime.events:
            if event.event_type == EventType.TOOL_CALL:
                tool_names.append(event.tool_name)

        # Write child events.jsonl
        child_artifact_dir = self.artifact_root / child_run_id
        events_file = child_artifact_dir / "events.jsonl"
        with events_file.open("w") as f:
            for event in runtime.events:
                f.write(event.model_dump_json() + "\n")

        # Write registry snapshot
        snapshot_file = child_artifact_dir / "registry_snapshot.json"
        snapshot_file.write_text(
            json.dumps(runtime.registry.snapshot(), indent=2)
        )

        result = ChildRunResult(
            run_id=child_run_id,
            parent_run_id=self.parent_run_id,
            status=state.terminal_result.status if state.terminal_result else "unknown",
            tool_call_count=state.tool_call_count,
            tool_names=tool_names,
            events=[e.model_dump() for e in runtime.events],
        )
        self._children[child_run_id] = result
        return result

    def build_envelope(
        self,
        child_run_id: str,
        agent_name: str,
        task: str,
        allowed_tools: list[str],
        denied_tools: list[str] | None = None,
        input_artifact_ids: list[str] | None = None,
    ) -> SubagentEnvelope:
        """Build a SubagentEnvelope for parent ingestion."""
        child_result = self._children.get(child_run_id)
        return SubagentEnvelope(
            child_run_id=child_run_id,
            parent_run_id=self.parent_run_id,
            agent_name=agent_name,
            task=task,
            allowed_tools=allowed_tools,
            denied_tools=denied_tools or [],
            input_artifact_ids=input_artifact_ids or [],
            result_artifact_id=f"{child_run_id}/result.json",
            tool_call_count=child_result.tool_call_count if child_result else 0,
            final_status=child_result.status if child_result else "completed",
            result_summary=f"Child {agent_name} completed with {child_result.tool_call_count} tool calls" if child_result else "",
            events_file=f"{child_run_id}/events.jsonl",
        )

    def ingest_child_result(
        self,
        envelope: SubagentEnvelope,
    ) -> Literal["accepted", "rejected", "deferred"]:
        """Ingest a child result into parent state.

        Returns whether the result was accepted, rejected, or deferred.
        """
        if envelope.final_status == "completed" and envelope.tool_call_count > 0:
            return "accepted"
        elif envelope.final_status == "failed":
            return "rejected"
        else:
            return "deferred"

    @property
    def child_count(self) -> int:
        return len(self._children)

    def get_child(self, child_run_id: str) -> ChildRunResult | None:
        return self._children.get(child_run_id)


# --- Scoped tool sets for each subagent type ---

SOURCE_RESEARCHER_TOOLS = [
    "research.search_web",
    "research.fetch_url",
    "research.fetch_release_notes",
    "research.fetch_changelog",
    "research.fetch_migration_guide",
    "research.rank_sources",
    "research.extract_source_cards",
    "research.dedupe_sources",
]

MIGRATION_REVIEWER_TOOLS = [
    "repo.git_diff",
    "report.read_evidence_graph",
    "migration.review_patch_links",
    "tests.read_report",
]

IMPACT_ANALYST_TOOLS = [
    "repo.search_text",
    "repo.read_files",
    "symbols.find_imports",
    "symbols.find_call_sites",
    "dependency.read_manifest",
    "migration.build_impact_graph",
]

TEST_FAILURE_ANALYST_TOOLS = [
    "tests.read_report",
    "repo.read_files",
    "symbols.find_call_sites",
    "tests.analyze_failures",
]
