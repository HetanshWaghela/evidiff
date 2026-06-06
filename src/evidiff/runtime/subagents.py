"""Subagent orchestration: child runtimes, scoped registries, structured results."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable, Literal, TypeAlias, cast

from pydantic import BaseModel, Field

from evidiff.models.migration import MigrationReviewVerdict
from evidiff.runtime.agent import AgentRuntime, RunBudget
from evidiff.runtime.artifacts import ArtifactStore
from evidiff.runtime.errors import SubagentFailedError, ToolNotFoundError
from evidiff.runtime.events import (
    EventType,
)
from evidiff.runtime.model_client import AgentDecision, FakeModelClient, ModelClient
from evidiff.runtime.registry import AgentState, ToolRegistry, ToolSpec


SubagentStatus: TypeAlias = Literal["completed", "blocked", "failed", "budget_exceeded"]


class ChildToolExecution(BaseModel):
    """Observed result of one tool call made by a child runtime."""

    tool_name: str
    succeeded: bool
    output: dict[str, Any] | None = None
    error: str | None = None


class SubagentResultPayload(BaseModel):
    """Structured result returned by a child runtime."""

    kind: Literal["generic", "migration_review"] = "generic"
    summary: str = ""
    tool_executions: list[ChildToolExecution] = Field(default_factory=list)
    migration_review_verdict: MigrationReviewVerdict | None = None


class SubagentEnvelope(BaseModel):
    """Envelope for subagent results passed back to parent."""

    child_run_id: str
    parent_run_id: str
    agent_name: str
    task: str
    allowed_tools: list[str] = Field(default_factory=list)
    denied_tools: list[str] = Field(default_factory=list)
    input_artifact_ids: list[str] = Field(default_factory=list)
    result_artifact_id: str
    tool_call_count: int = 0
    final_status: SubagentStatus = "completed"
    result_summary: str = ""
    events_file: str = ""


class ChildRunContext(BaseModel):
    """Immutable metadata used to audit a child after execution."""

    agent_name: str
    task: str
    allowed_tools: list[str] = Field(default_factory=list)
    input_artifact_ids: list[str] = Field(default_factory=list)


class ChildRunResult(BaseModel):
    """Result from a child runtime run."""

    run_id: str
    parent_run_id: str
    agent_name: str
    task: str
    status: SubagentStatus = "completed"
    tool_call_count: int = 0
    tool_names: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    input_artifact_ids: list[str] = Field(default_factory=list)
    scope_violations: list[str] = Field(default_factory=list)
    result_artifact_id: str
    payload: SubagentResultPayload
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
        self.artifact_store = ArtifactStore(artifact_root)
        self._children: dict[str, ChildRunResult] = {}
        self._child_contexts: dict[str, ChildRunContext] = {}
        self._recursion_enabled = False

    def create_child_runtime(
        self,
        agent_name: str,
        task: str,
        allowed_tools: list[str],
        input_artifact_ids: list[str] | None = None,
        initial_tool_results: dict[str, Any] | None = None,
        budget_steps: int = 30,
    ) -> tuple[AgentRuntime, str]:
        """Create a child runtime with scoped registry and budget.

        Returns (runtime, child_run_id).
        """
        child_run_id = f"child_{uuid.uuid4().hex[:12]}"

        # Build scoped registry
        child_registry = self._build_scoped_registry(allowed_tools)

        # Create child artifact directory only after validating the scope.
        child_artifact_dir = self.artifact_root / child_run_id
        child_artifact_dir.mkdir(parents=True, exist_ok=True)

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
        runtime.state.current_state = {
            "source_researcher": AgentState.RESEARCH_UPSTREAM,
            "migration_reviewer": AgentState.REVIEW,
            "impact_analyst": AgentState.MAP_IMPACT,
            "test_failure_analyst": AgentState.ANALYZE_FAILURE,
        }.get(agent_name, AgentState.INIT)
        runtime._tool_results.update(initial_tool_results or {})
        self._child_contexts[child_run_id] = ChildRunContext(
            agent_name=agent_name,
            task=task,
            allowed_tools=child_registry.all_names(),
            input_artifact_ids=input_artifact_ids or [],
        )

        return runtime, child_run_id

    def _build_scoped_registry(self, allowed_tools: list[str]) -> ToolRegistry:
        """Build a registry containing only allowed tools."""
        from evidiff.tools.catalog import build_tool_catalog

        full_catalog = build_tool_catalog()
        catalog_by_name = {spec.name: spec for spec in full_catalog}
        missing_tools = sorted(set(allowed_tools).difference(catalog_by_name))
        if missing_tools:
            raise ToolNotFoundError(", ".join(missing_tools))

        scoped = ToolRegistry()

        for tool_name in dict.fromkeys(allowed_tools):
            spec = catalog_by_name[tool_name]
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
                policy_scopes=spec.policy_scopes,
                timeout_seconds=spec.timeout_seconds,
                retry_policy=spec.retry_policy,
                visible_in_states=spec.visible_in_states,
                output_artifact_types=spec.output_artifact_types,
                composes_with=spec.composes_with,
                support_tier=spec.support_tier,
                supported=spec.supported,
                promotes_to=spec.promotes_to,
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
        context = self._child_contexts.get(child_run_id)
        if context is None:
            raise SubagentFailedError(child_run_id, "child runtime context is missing")

        # Propagate run_id to child executor for span attributes
        if hasattr(runtime.executor, "set_run_id"):
            runtime.executor.set_run_id(child_run_id)

        if runtime.executor.tracer:
            with runtime.executor.tracer.start_span(
                "subagent.run",
                {
                    "child.run_id": child_run_id,
                    "parent.run_id": self.parent_run_id,
                    "agent.name": context.agent_name,
                    "run.id": child_run_id,
                },
            ):
                state = await runtime.run()
        else:
            state = await runtime.run()

        tool_names: list[str] = []
        tool_executions: list[ChildToolExecution] = []
        for event in runtime.events:
            if event.event_type == EventType.TOOL_CALL:
                tool_names.append(event.tool_name)
            elif event.event_type == EventType.TOOL_RESULT:
                output = event.result.get("output")
                tool_executions.append(
                    ChildToolExecution(
                        tool_name=event.tool_name,
                        succeeded=True,
                        output=output if isinstance(output, dict) else {"value": output},
                    )
                )
            elif event.event_type == EventType.TOOL_ERROR:
                tool_executions.append(
                    ChildToolExecution(
                        tool_name=event.tool_name,
                        succeeded=False,
                        error=event.error_message,
                    )
                )

        scope_violations = sorted(
            {tool_name for tool_name in tool_names if tool_name not in context.allowed_tools}
        )
        terminal_status = (
            state.terminal_result.status if state.terminal_result else "failed"
        )
        status = self._normalize_status(terminal_status)
        error = None
        if scope_violations:
            status = "failed"
            error = f"Child attempted tools outside scoped registry: {scope_violations}"

        payload = self._build_result_payload(
            context=context,
            status=status,
            summary=state.terminal_result.summary if state.terminal_result else "",
            tool_executions=tool_executions,
            scope_violations=scope_violations,
        )
        result_artifact_id = f"subagent_result_{child_run_id}"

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
            agent_name=context.agent_name,
            task=context.task,
            status=status,
            tool_call_count=state.tool_call_count,
            tool_names=tool_names,
            allowed_tools=context.allowed_tools,
            input_artifact_ids=context.input_artifact_ids,
            scope_violations=scope_violations,
            result_artifact_id=result_artifact_id,
            payload=payload,
            events=[e.model_dump() for e in runtime.events],
            error=error,
        )
        self.artifact_store.write_model(
            artifact_id=result_artifact_id,
            model=result,
            artifact_type="subagent_results",
            writer_tool=f"subagents.{context.agent_name}",
            parent_artifact_ids=context.input_artifact_ids,
            filename=f"{child_run_id}/result.json",
        )
        self._children[child_run_id] = result
        return result

    @staticmethod
    def _normalize_status(status: str) -> SubagentStatus:
        """Normalize arbitrary model final statuses into the runtime contract."""
        if status in {"completed", "blocked", "failed", "budget_exceeded"}:
            return cast(SubagentStatus, status)
        return "failed"

    def _build_result_payload(
        self,
        context: ChildRunContext,
        status: SubagentStatus,
        summary: str,
        tool_executions: list[ChildToolExecution],
        scope_violations: list[str],
    ) -> SubagentResultPayload:
        """Build a typed payload strictly from observed child execution."""
        if context.agent_name != "migration_reviewer":
            return SubagentResultPayload(
                summary=summary,
                tool_executions=tool_executions,
            )

        review_execution = next(
            (
                execution
                for execution in reversed(tool_executions)
                if execution.tool_name == "migration.review_patch_links"
                and execution.succeeded
            ),
            None,
        )
        if scope_violations:
            verdict = MigrationReviewVerdict(
                recommendation="reject",
                missing_evidence=[
                    f"unauthorized tool attempted: {tool_name}"
                    for tool_name in scope_violations
                ],
                risk_category="blocked",
                rationale="Reviewer violated its scoped tool contract.",
            )
        elif status != "completed":
            verdict = MigrationReviewVerdict(
                recommendation="reject",
                missing_evidence=["reviewer child did not complete successfully"],
                risk_category="blocked",
                rationale=f"Reviewer child ended with status {status}.",
            )
        elif review_execution is None or review_execution.output is None:
            verdict = MigrationReviewVerdict(
                recommendation="reject",
                missing_evidence=["migration.review_patch_links result missing"],
                risk_category="blocked",
                rationale="Reviewer completed without producing a patch-link review result.",
            )
        elif isinstance(review_execution.output.get("verdict"), dict):
            try:
                verdict = MigrationReviewVerdict.model_validate(
                    review_execution.output["verdict"]
                )
            except (TypeError, ValueError) as exc:
                verdict = MigrationReviewVerdict(
                    recommendation="reject",
                    missing_evidence=["migration review verdict is malformed"],
                    risk_category="blocked",
                    rationale=f"Reviewer tool returned an invalid verdict: {exc}",
                )
        else:
            complete = bool(review_execution.output.get("complete", False))
            missing_links = [
                str(item) for item in review_execution.output.get("missing_links", [])
            ]
            try:
                coverage = float(review_execution.output.get("coverage", 0.0))
            except (TypeError, ValueError):
                coverage = 0.0
                missing_links.append("migration review coverage is malformed")
            recommendation: Literal["accept", "revise", "reject"]
            recommendation = (
                "accept"
                if complete and coverage == 1.0 and not missing_links
                else "revise"
            )
            verdict = MigrationReviewVerdict(
                recommendation=recommendation,
                missing_evidence=missing_links,
                risk_category="low" if recommendation == "accept" else "high",
                rationale=(
                    "All reviewed patch links are complete."
                    if recommendation == "accept"
                    else "Patch-link review found missing evidence."
                ),
            )

        return SubagentResultPayload(
            kind="migration_review",
            summary=summary,
            tool_executions=tool_executions,
            migration_review_verdict=verdict,
        )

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
        if child_result is None:
            raise SubagentFailedError(child_run_id, "child result is missing")
        if agent_name != child_result.agent_name or task != child_result.task:
            raise SubagentFailedError(child_run_id, "child identity metadata mismatch")
        if set(allowed_tools) != set(child_result.allowed_tools):
            raise SubagentFailedError(child_run_id, "child scoped registry metadata mismatch")
        if set(denied_tools or []).intersection(child_result.allowed_tools):
            raise SubagentFailedError(child_run_id, "denied tool exists in child registry")
        if (
            input_artifact_ids is not None
            and input_artifact_ids != child_result.input_artifact_ids
        ):
            raise SubagentFailedError(child_run_id, "child input artifact metadata mismatch")
        try:
            self.artifact_store.resolve(child_result.result_artifact_id)
        except (KeyError, FileNotFoundError) as exc:
            raise SubagentFailedError(
                child_run_id, "child result artifact does not resolve"
            ) from exc

        return SubagentEnvelope(
            child_run_id=child_run_id,
            parent_run_id=self.parent_run_id,
            agent_name=agent_name,
            task=task,
            allowed_tools=child_result.allowed_tools,
            denied_tools=denied_tools or [],
            input_artifact_ids=child_result.input_artifact_ids,
            result_artifact_id=child_result.result_artifact_id,
            tool_call_count=child_result.tool_call_count,
            final_status=child_result.status,
            result_summary=child_result.payload.summary,
            events_file=f"{child_run_id}/events.jsonl",
        )

    def ingest_child_result(
        self,
        envelope: SubagentEnvelope,
    ) -> Literal["accepted", "rejected", "deferred"]:
        """Ingest a child result into parent state.

        Returns whether the result was accepted, rejected, or deferred.
        """
        try:
            child_result = self.read_result_artifact(envelope.result_artifact_id)
        except (KeyError, FileNotFoundError, ValueError):
            return "rejected"

        if (
            child_result.run_id != envelope.child_run_id
            or child_result.parent_run_id != envelope.parent_run_id
            or child_result.result_artifact_id != envelope.result_artifact_id
            or child_result.agent_name != envelope.agent_name
            or child_result.task != envelope.task
            or child_result.status != envelope.final_status
            or child_result.tool_call_count != envelope.tool_call_count
            or child_result.payload.summary != envelope.result_summary
            or set(child_result.allowed_tools) != set(envelope.allowed_tools)
            or child_result.input_artifact_ids != envelope.input_artifact_ids
            or child_result.scope_violations
        ):
            return "rejected"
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

    def resolve_result_artifact(self, result_artifact_id: str) -> Path:
        """Resolve a child result artifact ID to its immutable result.json file."""
        return self.artifact_store.resolve(result_artifact_id)

    def read_result_artifact(self, result_artifact_id: str) -> ChildRunResult:
        """Read and validate a persisted child result artifact."""
        data = self.artifact_store.read_json(result_artifact_id)
        return ChildRunResult.model_validate(data)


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
