"""Subagent tools: spawn_source_researcher, spawn_migration_reviewer,
spawn_impact_analyst, spawn_test_failure_analyst."""

from __future__ import annotations

import uuid
from typing import Any, Literal, TypeAlias

from pydantic import BaseModel, Field

from evidiff.models.migration import MigrationReviewVerdict
from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel, AgentState
from evidiff.runtime.subagents import (
    SubagentEnvelope,
    SubagentManager,
    SubagentResultPayload,
    SOURCE_RESEARCHER_TOOLS,
    MIGRATION_REVIEWER_TOOLS,
    IMPACT_ANALYST_TOOLS,
    TEST_FAILURE_ANALYST_TOOLS,
)


# --- Input/Output Models ---


SpawnStatus: TypeAlias = Literal[
    "pending", "completed", "blocked", "failed", "budget_exceeded", "error"
]


class SpawnSubagentOutput(BaseModel):
    """Typed parent-facing result for a subagent spawn tool."""

    envelope: SubagentEnvelope | None = None
    result: SubagentResultPayload | None = None
    status: SpawnStatus = "pending"
    child_run_id: str = ""
    error: str | None = None


class SpawnSourceResearcherInput(BaseModel):
    task: str = ""
    input_artifact_ids: list[str] = Field(default_factory=list)
    budget_steps: int = 30


class SpawnSourceResearcherOutput(SpawnSubagentOutput):
    """Typed source researcher spawn result."""


class SpawnMigrationReviewerInput(BaseModel):
    task: str = ""
    input_artifact_ids: list[str] = Field(default_factory=list)
    budget_steps: int = 20
    recipe: dict[str, Any] = Field(default_factory=dict)
    evidence_graph: dict[str, Any] = Field(default_factory=dict)
    applied_hunks: list[dict[str, Any]] = Field(default_factory=list)
    verification_report: dict[str, Any] = Field(default_factory=dict)


class SpawnMigrationReviewerOutput(SpawnSubagentOutput):
    """Typed migration reviewer spawn result."""

    review_verdict: MigrationReviewVerdict | None = None


class SpawnImpactAnalystInput(BaseModel):
    task: str = ""
    input_artifact_ids: list[str] = Field(default_factory=list)
    budget_steps: int = 25


class SpawnImpactAnalystOutput(SpawnSubagentOutput):
    """Typed impact analyst spawn result."""


class SpawnTestFailureAnalystInput(BaseModel):
    task: str = ""
    input_artifact_ids: list[str] = Field(default_factory=list)
    budget_steps: int = 20


class SpawnTestFailureAnalystOutput(SpawnSubagentOutput):
    """Typed test failure analyst spawn result."""


# --- Tool implementations ---


async def spawn_source_researcher(
    args: SpawnSourceResearcherInput,
    manager: SubagentManager | None = None,
) -> SpawnSourceResearcherOutput:
    """Spawn a source researcher subagent with scoped network tools."""
    if manager is None:
        return SpawnSourceResearcherOutput(
            status="error",
            child_run_id="",
            error="SubagentManager not initialized",
        )

    runtime, child_run_id = manager.create_child_runtime(
        agent_name="source_researcher",
        task=args.task,
        allowed_tools=SOURCE_RESEARCHER_TOOLS,
        input_artifact_ids=args.input_artifact_ids,
        budget_steps=args.budget_steps,
    )

    child_result = await manager.run_child(runtime, child_run_id)
    envelope = manager.build_envelope(
        child_run_id=child_run_id,
        agent_name="source_researcher",
        task=args.task,
        allowed_tools=SOURCE_RESEARCHER_TOOLS,
        denied_tools=["repo.read_files", "repo.search_text", "migration.apply_patch"],
        input_artifact_ids=args.input_artifact_ids,
    )

    return SpawnSourceResearcherOutput(
        envelope=envelope,
        result=child_result.payload,
        status=envelope.final_status,
        child_run_id=child_run_id,
    )


async def spawn_migration_reviewer(
    args: SpawnMigrationReviewerInput,
    manager: SubagentManager | None = None,
) -> SpawnMigrationReviewerOutput:
    """Spawn a migration reviewer subagent with diff/evidence/report tools."""
    if manager is None:
        return SpawnMigrationReviewerOutput(
            status="error",
            child_run_id="",
            error="SubagentManager not initialized",
        )

    input_artifact_ids = list(args.input_artifact_ids)
    review_inputs = {
        "recipe": args.recipe,
        "evidence_graph": args.evidence_graph,
        "applied_hunks": args.applied_hunks,
        "verification_report": args.verification_report,
    }
    if any(review_inputs.values()):
        artifact_id = f"review_input_{uuid.uuid4().hex[:12]}"
        manager.artifact_store.write_json(
            artifact_id=artifact_id,
            data=review_inputs,
            artifact_type="review_inputs",
            writer_tool="subagents.spawn_migration_reviewer",
        )
        input_artifact_ids.append(artifact_id)

    runtime, child_run_id = manager.create_child_runtime(
        agent_name="migration_reviewer",
        task=args.task,
        allowed_tools=MIGRATION_REVIEWER_TOOLS,
        input_artifact_ids=input_artifact_ids,
        initial_tool_results={"subagents.review_input": {"output": review_inputs}},
        budget_steps=args.budget_steps,
    )

    child_result = await manager.run_child(runtime, child_run_id)
    envelope = manager.build_envelope(
        child_run_id=child_run_id,
        agent_name="migration_reviewer",
        task=args.task,
        allowed_tools=MIGRATION_REVIEWER_TOOLS,
        denied_tools=["migration.apply_patch", "migration.apply_recipe"],
        input_artifact_ids=input_artifact_ids,
    )

    return SpawnMigrationReviewerOutput(
        envelope=envelope,
        result=child_result.payload,
        review_verdict=child_result.payload.migration_review_verdict,
        status=envelope.final_status,
        child_run_id=child_run_id,
    )


async def spawn_impact_analyst(
    args: SpawnImpactAnalystInput,
    manager: SubagentManager | None = None,
) -> SpawnImpactAnalystOutput:
    """Spawn an impact analyst subagent with repo/symbol tools."""
    if manager is None:
        return SpawnImpactAnalystOutput(
            status="error",
            child_run_id="",
            error="SubagentManager not initialized",
        )

    runtime, child_run_id = manager.create_child_runtime(
        agent_name="impact_analyst",
        task=args.task,
        allowed_tools=IMPACT_ANALYST_TOOLS,
        input_artifact_ids=args.input_artifact_ids,
        budget_steps=args.budget_steps,
    )

    child_result = await manager.run_child(runtime, child_run_id)
    envelope = manager.build_envelope(
        child_run_id=child_run_id,
        agent_name="impact_analyst",
        task=args.task,
        allowed_tools=IMPACT_ANALYST_TOOLS,
        denied_tools=["migration.apply_patch"],
        input_artifact_ids=args.input_artifact_ids,
    )

    return SpawnImpactAnalystOutput(
        envelope=envelope,
        result=child_result.payload,
        status=envelope.final_status,
        child_run_id=child_run_id,
    )


async def spawn_test_failure_analyst(
    args: SpawnTestFailureAnalystInput,
    manager: SubagentManager | None = None,
) -> SpawnTestFailureAnalystOutput:
    """Spawn a test failure analyst subagent with test/repo tools."""
    if manager is None:
        return SpawnTestFailureAnalystOutput(
            status="error",
            child_run_id="",
            error="SubagentManager not initialized",
        )

    runtime, child_run_id = manager.create_child_runtime(
        agent_name="test_failure_analyst",
        task=args.task,
        allowed_tools=TEST_FAILURE_ANALYST_TOOLS,
        input_artifact_ids=args.input_artifact_ids,
        budget_steps=args.budget_steps,
    )

    child_result = await manager.run_child(runtime, child_run_id)
    envelope = manager.build_envelope(
        child_run_id=child_run_id,
        agent_name="test_failure_analyst",
        task=args.task,
        allowed_tools=TEST_FAILURE_ANALYST_TOOLS,
        denied_tools=["migration.apply_patch"],
        input_artifact_ids=args.input_artifact_ids,
    )

    return SpawnTestFailureAnalystOutput(
        envelope=envelope,
        result=child_result.payload,
        status=envelope.final_status,
        child_run_id=child_run_id,
    )


# --- Tool Specs ---


def build_subagent_tools(manager: SubagentManager | None = None) -> list[ToolSpec]:
    """Build subagent tool specs with bound manager."""
    tools = []

    async def _spawn_source(args: SpawnSourceResearcherInput) -> SpawnSourceResearcherOutput:
        return await spawn_source_researcher(args, manager)

    async def _spawn_reviewer(args: SpawnMigrationReviewerInput) -> SpawnMigrationReviewerOutput:
        return await spawn_migration_reviewer(args, manager)

    async def _spawn_impact(args: SpawnImpactAnalystInput) -> SpawnImpactAnalystOutput:
        return await spawn_impact_analyst(args, manager)

    async def _spawn_test(args: SpawnTestFailureAnalystInput) -> SpawnTestFailureAnalystOutput:
        return await spawn_test_failure_analyst(args, manager)

    tools.append(ToolSpec(
        name="subagents.spawn_source_researcher",
        namespace="subagents",
        description="Spawn source researcher subagent with scoped network tools",
        input_model=SpawnSourceResearcherInput,
        output_model=SpawnSourceResearcherOutput,
        side_effect=SideEffect.SUBAGENT,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.RESEARCH_UPSTREAM],
    ).with_impl(_spawn_source))

    tools.append(ToolSpec(
        name="subagents.spawn_migration_reviewer",
        namespace="subagents",
        description="Spawn migration reviewer subagent with diff/evidence tools",
        input_model=SpawnMigrationReviewerInput,
        output_model=SpawnMigrationReviewerOutput,
        side_effect=SideEffect.SUBAGENT,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.REVIEW],
    ).with_impl(_spawn_reviewer))

    tools.append(ToolSpec(
        name="subagents.spawn_impact_analyst",
        namespace="subagents",
        description="Spawn impact analyst subagent with repo/symbol tools",
        input_model=SpawnImpactAnalystInput,
        output_model=SpawnImpactAnalystOutput,
        side_effect=SideEffect.SUBAGENT,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.MAP_IMPACT],
    ).with_impl(_spawn_impact))

    tools.append(ToolSpec(
        name="subagents.spawn_test_failure_analyst",
        namespace="subagents",
        description="Spawn test failure analyst subagent with test/repo tools",
        input_model=SpawnTestFailureAnalystInput,
        output_model=SpawnTestFailureAnalystOutput,
        side_effect=SideEffect.SUBAGENT,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.VERIFY, AgentState.ANALYZE_FAILURE],
    ).with_impl(_spawn_test))

    return tools
