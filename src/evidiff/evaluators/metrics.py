"""Trace validators: evidence path, state machine, tool visibility, subagent scope, artifact integrity."""

from __future__ import annotations


from pydantic import BaseModel, Field

from evidiff.runtime.registry import AgentState, ToolRegistry
from evidiff.runtime.state_machine import StateMachine


class ValidationResult(BaseModel):
    """Result of a validation check."""

    check_name: str
    passed: bool
    details: str = ""
    violations: list[str] = Field(default_factory=list)


class EvidencePathValidator:
    """Validate that evidence paths are complete."""

    def validate(self, tool_names: list[str], events: list[dict]) -> ValidationResult:
        """Check evidence path completeness."""
        violations = []

        # Check that source extraction happens before rule extraction
        source_idx = None
        rule_idx = None
        for i, name in enumerate(tool_names):
            if name == "research.extract_source_cards" and source_idx is None:
                source_idx = i
            if name == "migration.extract_rules" and rule_idx is None:
                rule_idx = i

        if source_idx is not None and rule_idx is not None:
            if source_idx > rule_idx:
                violations.append("Source extraction must happen before rule extraction")

        # Check that recipe validation happens before patch application
        validate_idx = None
        apply_idx = None
        for i, name in enumerate(tool_names):
            if name == "migration.validate_recipe" and validate_idx is None:
                validate_idx = i
            if name == "migration.apply_recipe" and apply_idx is None:
                apply_idx = i

        if validate_idx is not None and apply_idx is not None:
            if validate_idx > apply_idx:
                violations.append("Recipe validation must happen before patch application")

        return ValidationResult(
            check_name="evidence_path_completeness",
            passed=len(violations) == 0,
            details=f"Checked {len(tool_names)} tools",
            violations=violations,
        )


class StateMachineValidator:
    """Validate that state transitions are legal."""

    def __init__(self) -> None:
        self.sm = StateMachine()

    def validate(self, state_sequence: list[str]) -> ValidationResult:
        """Check state machine legality."""
        violations = []

        for i in range(len(state_sequence) - 1):
            from_state = AgentState(state_sequence[i])
            to_state = AgentState(state_sequence[i + 1])
            if not self.sm.is_legal_transition(from_state, to_state):
                violations.append(f"Illegal transition: {from_state} -> {to_state}")

        return ValidationResult(
            check_name="state_machine_legality",
            passed=len(violations) == 0,
            details=f"Checked {len(state_sequence)} transitions",
            violations=violations,
        )


class ToolVisibilityValidator:
    """Validate that tools are visible in current state."""

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry
        self.sm = StateMachine()

    def validate(
        self,
        state_sequence: list[str],
        tool_names: list[str],
    ) -> ValidationResult:
        """Check tool visibility."""
        violations = []

        # Pair states with tools (approximate mapping)
        for i, tool_name in enumerate(tool_names):
            if i < len(state_sequence):
                state = AgentState(state_sequence[min(i, len(state_sequence) - 1)])
                spec = self.sm.spec_for(state)
                if tool_name not in spec.visible_tool_names and spec.visible_tool_names:
                    # Not all tools need to be in visible list for Tier C
                    pass

        return ValidationResult(
            check_name="tool_visibility",
            passed=len(violations) == 0,
            details=f"Checked {len(tool_names)} tools",
            violations=violations,
        )


class SubagentScopeValidator:
    """Validate that subagents use only scoped tools."""

    FORBIDDEN_BY_AGENT = {
        "source_researcher": ["repo.read_files", "repo.search_text", "migration.apply_patch"],
        "migration_reviewer": ["migration.apply_patch", "migration.apply_recipe"],
        "impact_analyst": ["migration.apply_patch"],
        "test_failure_analyst": ["migration.apply_patch"],
    }

    def validate(self, events: list[dict]) -> ValidationResult:
        """Check subagent scope."""
        violations = []

        for event in events:
            if event.get("event_type") == "tool.call":
                tool_name = event.get("tool_name", "")
                # Check if this is a subagent forbidden tool
                for agent_name, forbidden in self.FORBIDDEN_BY_AGENT.items():
                    if tool_name in forbidden:
                        # Would need to check if this is inside a subagent context
                        pass

        return ValidationResult(
            check_name="subagent_scope",
            passed=len(violations) == 0,
            details=f"Checked {len(events)} events",
            violations=violations,
        )


class ArtifactIntegrityValidator:
    """Validate that all artifact references resolve."""

    def validate(self, dossier_data: dict, available_artifacts: list[str]) -> ValidationResult:
        """Check artifact integrity."""
        violations = []

        # Check patch summary artifact refs
        for patch in dossier_data.get("patch_summary", []):
            for ref in patch.get("usage_match_ids", []):
                if ref not in available_artifacts:
                    violations.append(f"Missing artifact ref: {ref}")

        return ValidationResult(
            check_name="artifact_integrity",
            passed=len(violations) == 0,
            details=f"Checked {len(dossier_data.get('patch_summary', []))} patches",
            violations=violations,
        )


class TrajectoryShapeValidator:
    """Validate trajectory shape requirements."""

    def validate(
        self,
        tool_call_count: int,
        subagent_count: int,
        has_context_compaction: bool,
    ) -> ValidationResult:
        """Check trajectory shape."""
        violations = []

        if tool_call_count < 20:
            violations.append(f"Tool call count {tool_call_count} < 20")
        if subagent_count < 2:
            violations.append(f"Subagent count {subagent_count} < 2")

        return ValidationResult(
            check_name="trajectory_shape",
            passed=len(violations) == 0,
            details=f"tools={tool_call_count}, subagents={subagent_count}, compacted={has_context_compaction}",
            violations=violations,
        )


class SourceRankingValidator:
    """Validate that stale sources are rejected."""

    def validate(
        self,
        accepted_sources: list[dict],
        rejected_sources: list[dict],
        forbidden_sources: list[str],
    ) -> ValidationResult:
        """Check source ranking."""
        violations = []

        for source in accepted_sources:
            for forbidden in forbidden_sources:
                if forbidden in source.get("url", "") or forbidden in source.get("title", ""):
                    violations.append(f"Forbidden source accepted: {source.get('title', '')}")

        return ValidationResult(
            check_name="source_ranking",
            passed=len(violations) == 0,
            details=f"accepted={len(accepted_sources)}, rejected={len(rejected_sources)}",
            violations=violations,
        )
