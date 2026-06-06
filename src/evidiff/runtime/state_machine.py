"""State machine with StateSpec and PromotionGateResult."""

from __future__ import annotations

from pydantic import BaseModel, Field

from evidiff.runtime.registry import AgentState


class StateSpec(BaseModel):
    """Specification for a state in the agent state machine."""

    state: AgentState
    required_artifact_types: list[str] = Field(default_factory=list)
    produced_artifact_types: list[str] = Field(default_factory=list)
    visible_tool_names: list[str] = Field(default_factory=list)
    legal_next_states: list[AgentState] = Field(default_factory=list)
    recovery_states: list[AgentState] = Field(default_factory=list)
    gate_name: str = ""


class PromotionGateResult(BaseModel):
    """Result of evaluating a promotion gate."""

    passed: bool = False
    missing_artifacts: list[str] = Field(default_factory=list)
    failed_invariants: list[str] = Field(default_factory=list)
    next_state: AgentState | None = None
    blocked_reason: str | None = None


# --- State Machine ---


# Legal transitions from PLAN.md
TRANSITIONS: dict[AgentState, list[AgentState]] = {
    AgentState.INIT: [AgentState.DISCOVER_REPO],
    AgentState.DISCOVER_REPO: [AgentState.RESEARCH_UPSTREAM, AgentState.BLOCKED_POLICY],
    AgentState.RESEARCH_UPSTREAM: [AgentState.EXTRACT_RULES, AgentState.BLOCKED_EVIDENCE],
    AgentState.EXTRACT_RULES: [AgentState.MAP_IMPACT],
    AgentState.MAP_IMPACT: [AgentState.PLAN_RECIPE, AgentState.BLOCKED_EVIDENCE],
    AgentState.PLAN_RECIPE: [AgentState.APPLY_PATCH, AgentState.BLOCKED_EVIDENCE],
    AgentState.APPLY_PATCH: [AgentState.VERIFY, AgentState.BLOCKED_POLICY],
    AgentState.VERIFY: [AgentState.REVIEW, AgentState.ANALYZE_FAILURE],
    AgentState.ANALYZE_FAILURE: [AgentState.PLAN_RECIPE],
    AgentState.REVIEW: [AgentState.DOSSIER, AgentState.PLAN_RECIPE],
    AgentState.DOSSIER: [AgentState.DONE],
    AgentState.DONE: [],
    AgentState.BLOCKED_POLICY: [],
    AgentState.BLOCKED_EVIDENCE: [],
    AgentState.BLOCKED_BUDGET: [],
}

# Promotion gates: what must be true to advance from a state
GATES: dict[AgentState, str] = {
    AgentState.DISCOVER_REPO: "dependency_target_found",
    AgentState.RESEARCH_UPSTREAM: "accepted_source_cards_exist",
    AgentState.EXTRACT_RULES: "rules_have_source_claims",
    AgentState.MAP_IMPACT: "impact_graph_exists",
    AgentState.PLAN_RECIPE: "recipe_validated",
    AgentState.APPLY_PATCH: "recipe_validated",
    AgentState.VERIFY: "verification_report_exists",
    AgentState.REVIEW: "reviewer_result_exists",
    AgentState.DOSSIER: "dossier_complete",
}

# State specs with tool visibility
STATE_SPECS: dict[AgentState, StateSpec] = {
    AgentState.INIT: StateSpec(
        state=AgentState.INIT,
        visible_tool_names=["repo.prepare_workspace"],
        legal_next_states=[AgentState.DISCOVER_REPO],
        gate_name="",
    ),
    AgentState.DISCOVER_REPO: StateSpec(
        state=AgentState.DISCOVER_REPO,
        visible_tool_names=[
            "dependency.detect_managers", "dependency.read_manifest",
            "dependency.read_lockfile", "dependency.list_dependencies",
            "dependency.locate_dependency", "dependency.compare_versions",
            "repo.prepare_workspace",
            "repo.build_tree", "repo.detect_stack", "repo.search_text",
            "repo.read_file", "repo.read_files", "repo.find_configs",
            "repo.find_entrypoints",
            "symbols.find_imports",
        ],
        legal_next_states=[AgentState.RESEARCH_UPSTREAM, AgentState.BLOCKED_POLICY],
        gate_name="dependency_target_found",
    ),
    AgentState.RESEARCH_UPSTREAM: StateSpec(
        state=AgentState.RESEARCH_UPSTREAM,
        visible_tool_names=[
            "research.fetch_release_notes", "research.fetch_changelog",
            "research.rank_sources",
            "research.extract_source_cards", "research.dedupe_sources",
            "dependency.check_advisory",
            "subagents.spawn_source_researcher",
        ],
        legal_next_states=[AgentState.EXTRACT_RULES, AgentState.BLOCKED_EVIDENCE],
        gate_name="accepted_source_cards_exist",
    ),
    AgentState.EXTRACT_RULES: StateSpec(
        state=AgentState.EXTRACT_RULES,
        visible_tool_names=[
            "research.extract_source_cards", "research.rank_sources",
            "research.extract_claims",
            "migration.extract_rules", "migration.classify_breaking_changes",
        ],
        legal_next_states=[AgentState.MAP_IMPACT],
        gate_name="rules_have_source_claims",
    ),
    AgentState.MAP_IMPACT: StateSpec(
        state=AgentState.MAP_IMPACT,
        visible_tool_names=[
            "repo.search_text", "repo.read_files", "repo.find_configs",
            "symbols.find_imports", "symbols.find_call_sites",
            "dependency.read_manifest", "dependency.locate_dependency",
            "migration.build_impact_graph",
            "tests.detect_commands",
        ],
        legal_next_states=[AgentState.PLAN_RECIPE, AgentState.BLOCKED_EVIDENCE],
        gate_name="impact_graph_exists",
    ),
    AgentState.PLAN_RECIPE: StateSpec(
        state=AgentState.PLAN_RECIPE,
        visible_tool_names=[
            "migration.generate_recipe", "migration.validate_recipe",
            "report.read_evidence_graph",
            "tests.detect_commands",
        ],
        legal_next_states=[AgentState.APPLY_PATCH, AgentState.BLOCKED_EVIDENCE],
        gate_name="recipe_validated",
    ),
    AgentState.APPLY_PATCH: StateSpec(
        state=AgentState.APPLY_PATCH,
        visible_tool_names=[
            "migration.apply_recipe",
            "migration.validate_recipe",
        ],
        legal_next_states=[AgentState.VERIFY, AgentState.BLOCKED_POLICY],
        gate_name="recipe_validated",
    ),
    AgentState.VERIFY: StateSpec(
        state=AgentState.VERIFY,
        visible_tool_names=[
            "tests.detect_commands", "tests.select_impacted_tests",
            "tests.run_unit_tests",
            "tests.analyze_failures", "tests.read_report",
            "tests.build_verification_report",
        ],
        legal_next_states=[AgentState.REVIEW, AgentState.ANALYZE_FAILURE],
        gate_name="verification_report_exists",
    ),
    AgentState.ANALYZE_FAILURE: StateSpec(
        state=AgentState.ANALYZE_FAILURE,
        visible_tool_names=[
            "tests.analyze_failures", "tests.read_report",
            "repo.read_files", "symbols.find_call_sites",
        ],
        legal_next_states=[AgentState.PLAN_RECIPE],
        gate_name="",
    ),
    AgentState.REVIEW: StateSpec(
        state=AgentState.REVIEW,
        visible_tool_names=[
            "repo.git_diff", "report.read_evidence_graph",
            "migration.review_patch_links",
            "tests.read_report",
            "tests.build_verification_report",
            "report.build_evidence_graph",
            "subagents.spawn_migration_reviewer",
        ],
        legal_next_states=[AgentState.DOSSIER, AgentState.PLAN_RECIPE],
        gate_name="reviewer_result_exists",
    ),
    AgentState.DOSSIER: StateSpec(
        state=AgentState.DOSSIER,
        visible_tool_names=[
            "report.write_evidence_graph", "report.write_pr_dossier",
            "report.build_evidence_graph",
            "report.write_risk_register",
            "report.export_trace",
            "dependency.decision_score",
        ],
        legal_next_states=[AgentState.DONE],
        gate_name="dossier_complete",
    ),
    AgentState.DONE: StateSpec(
        state=AgentState.DONE,
        legal_next_states=[],
    ),
    AgentState.BLOCKED_POLICY: StateSpec(
        state=AgentState.BLOCKED_POLICY,
        legal_next_states=[],
    ),
    AgentState.BLOCKED_EVIDENCE: StateSpec(
        state=AgentState.BLOCKED_EVIDENCE,
        legal_next_states=[],
    ),
    AgentState.BLOCKED_BUDGET: StateSpec(
        state=AgentState.BLOCKED_BUDGET,
        legal_next_states=[],
    ),
}


class StateMachine:
    """Executable state machine with promotion gates."""

    def __init__(self) -> None:
        self._specs = STATE_SPECS
        self._transitions = TRANSITIONS
        self._gates = GATES

    def spec_for(self, state: AgentState) -> StateSpec:
        return self._specs.get(state, StateSpec(state=state))

    def legal_transitions(self, state: AgentState) -> list[AgentState]:
        return self._transitions.get(state, [])

    def is_legal_transition(self, from_state: AgentState, to_state: AgentState) -> bool:
        return to_state in self._transitions.get(from_state, [])

    def evaluate_gate(
        self,
        current_state: AgentState,
        artifact_ids: list[str] | None = None,
        has_accepted_sources: bool = False,
        rules_have_claims: bool = False,
        impact_graph_exists: bool = False,
        recipe_validated: bool = False,
        verification_exists: bool = False,
        reviewer_result_exists: bool = False,
        dossier_complete: bool = False,
    ) -> PromotionGateResult:
        """Evaluate the promotion gate for the current state."""
        gate_name = self._gates.get(current_state, "")

        if not gate_name:
            return PromotionGateResult(passed=True, next_state=current_state)

        conditions = {
            "dependency_target_found": lambda: bool(artifact_ids),
            "accepted_source_cards_exist": lambda: has_accepted_sources,
            "rules_have_source_claims": lambda: rules_have_claims,
            "impact_graph_exists": lambda: impact_graph_exists,
            "recipe_validated": lambda: recipe_validated,
            "verification_report_exists": lambda: verification_exists,
            "reviewer_result_exists": lambda: reviewer_result_exists,
            "dossier_complete": lambda: dossier_complete,
        }

        check = conditions.get(gate_name)
        if check and not check():
            legal = self._transitions.get(current_state, [])
            blocked_state = legal[0] if len(legal) == 1 and "blocked" in legal[0].value else None
            return PromotionGateResult(
                passed=False,
                failed_invariants=[gate_name],
                next_state=blocked_state,
                blocked_reason=f"Gate '{gate_name}' not satisfied",
            )

        return PromotionGateResult(passed=True)

    def advance_if_allowed(
        self,
        current_state: AgentState,
        target_state: AgentState,
        **gate_kwargs,
    ) -> tuple[AgentState, PromotionGateResult]:
        """Try to advance from current_state to target_state."""
        if not self.is_legal_transition(current_state, target_state):
            return current_state, PromotionGateResult(
                passed=False,
                failed_invariants=["illegal_transition"],
                blocked_reason=f"Cannot transition from {current_state} to {target_state}",
            )

        gate_result = self.evaluate_gate(current_state, **gate_kwargs)
        if not gate_result.passed:
            # Return to current state with blocked info
            return current_state, gate_result

        return target_state, gate_result
