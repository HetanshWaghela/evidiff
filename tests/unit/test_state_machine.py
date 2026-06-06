"""Tests for StateMachine: transitions, gates, illegal transitions."""

from __future__ import annotations


from evidiff.runtime.registry import AgentState
from evidiff.runtime.state_machine import StateMachine


class TestStateMachine:
    def setup_method(self) -> None:
        self.sm = StateMachine()

    def test_init_to_discover_repo(self) -> None:
        legal = self.sm.legal_transitions(AgentState.INIT)
        assert AgentState.DISCOVER_REPO in legal

    def test_discover_repo_to_research(self) -> None:
        legal = self.sm.legal_transitions(AgentState.DISCOVER_REPO)
        assert AgentState.RESEARCH_UPSTREAM in legal

    def test_illegal_transition_rejected(self) -> None:
        result, gate = self.sm.advance_if_allowed(
            AgentState.INIT, AgentState.RESEARCH_UPSTREAM
        )
        assert result == AgentState.INIT
        assert gate.passed is False
        assert "illegal_transition" in gate.failed_invariants

    def test_legal_transition_passes_gate(self) -> None:
        result, gate = self.sm.advance_if_allowed(
            AgentState.INIT,
            AgentState.DISCOVER_REPO,
            artifact_ids=["test.txt"],
        )
        assert result == AgentState.DISCOVER_REPO
        assert gate.passed is True

    def test_gate_blocks_when_condition_not_met(self) -> None:
        result, gate = self.sm.advance_if_allowed(
            AgentState.DISCOVER_REPO,
            AgentState.RESEARCH_UPSTREAM,
            artifact_ids=[],  # DISCOVER_REPO gate requires artifact_ids
        )
        assert result == AgentState.DISCOVER_REPO
        assert gate.passed is False
        assert "dependency_target_found" in gate.failed_invariants

    def test_gate_passes_when_condition_met(self) -> None:
        result, gate = self.sm.advance_if_allowed(
            AgentState.DISCOVER_REPO,
            AgentState.RESEARCH_UPSTREAM,
            artifact_ids=["test.txt"],  # DISCOVER_REPO gate requires artifact_ids
        )
        assert result == AgentState.RESEARCH_UPSTREAM
        assert gate.passed is True

    def test_full_happy_path(self) -> None:
        """Test the full state machine path: INIT -> ... -> DONE."""
        states = [
            (AgentState.INIT, AgentState.DISCOVER_REPO, {"artifact_ids": ["x"]}),
            (AgentState.DISCOVER_REPO, AgentState.RESEARCH_UPSTREAM, {"artifact_ids": ["x"]}),
            (AgentState.RESEARCH_UPSTREAM, AgentState.EXTRACT_RULES, {"has_accepted_sources": True}),
            (AgentState.EXTRACT_RULES, AgentState.MAP_IMPACT, {"rules_have_claims": True}),
            (AgentState.MAP_IMPACT, AgentState.PLAN_RECIPE, {"impact_graph_exists": True}),
            (AgentState.PLAN_RECIPE, AgentState.APPLY_PATCH, {"recipe_validated": True}),
            (AgentState.APPLY_PATCH, AgentState.VERIFY, {"recipe_validated": True}),
            (AgentState.VERIFY, AgentState.REVIEW, {"verification_exists": True}),
            (AgentState.REVIEW, AgentState.DOSSIER, {"reviewer_result_exists": True}),
            (AgentState.DOSSIER, AgentState.DONE, {"dossier_complete": True}),
        ]
        current = AgentState.INIT
        for from_s, to_s, kwargs in states:
            result, gate = self.sm.advance_if_allowed(current, to_s, **kwargs)
            assert gate.passed is True, f"Gate failed at {current}: {gate}"
            current = result
        assert current == AgentState.DONE

    def test_spec_for_returns_spec(self) -> None:
        spec = self.sm.spec_for(AgentState.DISCOVER_REPO)
        assert spec.state == AgentState.DISCOVER_REPO
        assert len(spec.visible_tool_names) > 0

    def test_done_has_no_transitions(self) -> None:
        legal = self.sm.legal_transitions(AgentState.DONE)
        assert len(legal) == 0

    def test_blocked_has_no_transitions(self) -> None:
        legal = self.sm.legal_transitions(AgentState.BLOCKED_POLICY)
        assert len(legal) == 0

    def test_evaluate_gate_no_gate_always_passes(self) -> None:
        gate = self.sm.evaluate_gate(AgentState.INIT)
        assert gate.passed is True

    def test_analyze_failure_to_plan_recipe(self) -> None:
        result, gate = self.sm.advance_if_allowed(
            AgentState.ANALYZE_FAILURE, AgentState.PLAN_RECIPE
        )
        assert result == AgentState.PLAN_RECIPE
        assert gate.passed is True
