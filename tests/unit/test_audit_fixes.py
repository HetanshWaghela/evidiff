"""Regression tests for Phase F audit findings."""

from __future__ import annotations

from evidiff.runtime.registry import AgentState
from evidiff.runtime.state_machine import STATE_SPECS, StateMachine
from evidiff.runtime.policy import _command_matches
from evidiff.tools.catalog import build_tool_catalog


class TestStateSpecsReachability:
    """Verify implemented tools are reachable via STATE_SPECS."""

    def test_check_advisory_visible_in_research_upstream(self) -> None:
        spec = STATE_SPECS[AgentState.RESEARCH_UPSTREAM]
        assert "dependency.check_advisory" in spec.visible_tool_names

    def test_decision_score_visible_in_dossier(self) -> None:
        spec = STATE_SPECS[AgentState.DOSSIER]
        assert "dependency.decision_score" in spec.visible_tool_names

    def test_fetch_release_notes_visible_in_research(self) -> None:
        spec = STATE_SPECS[AgentState.RESEARCH_UPSTREAM]
        assert "research.fetch_release_notes" in spec.visible_tool_names

    def test_fetch_changelog_visible_in_research(self) -> None:
        spec = STATE_SPECS[AgentState.RESEARCH_UPSTREAM]
        assert "research.fetch_changelog" in spec.visible_tool_names

    def test_write_risk_register_visible_in_dossier(self) -> None:
        spec = STATE_SPECS[AgentState.DOSSIER]
        assert "report.write_risk_register" in spec.visible_tool_names

    def test_export_trace_visible_in_dossier(self) -> None:
        spec = STATE_SPECS[AgentState.DOSSIER]
        assert "report.export_trace" in spec.visible_tool_names


class TestTierCNotInStateSpecs:
    """Tier C unsupported stubs should not waste model turns in STATE_SPECS."""

    def _all_visible_tools(self) -> set[str]:
        tools: set[str] = set()
        for spec in STATE_SPECS.values():
            tools.update(spec.visible_tool_names)
        return tools

    def test_search_web_not_visible(self) -> None:
        assert "research.search_web" not in self._all_visible_tools()

    def test_fetch_url_not_visible(self) -> None:
        assert "research.fetch_url" not in self._all_visible_tools()

    def test_fetch_migration_guide_not_visible(self) -> None:
        assert "research.fetch_migration_guide" not in self._all_visible_tools()

    def test_find_definitions_not_visible(self) -> None:
        assert "symbols.find_definitions" not in self._all_visible_tools()

    def test_trace_call_path_not_visible(self) -> None:
        assert "symbols.trace_call_path" not in self._all_visible_tools()

    def test_run_command_not_visible(self) -> None:
        assert "tests.run_command" not in self._all_visible_tools()

    def test_write_memo_not_visible(self) -> None:
        assert "report.write_memo" not in self._all_visible_tools()

    def test_parse_typescript_not_visible(self) -> None:
        assert "symbols.parse_typescript" not in self._all_visible_tools()

    def test_build_usage_graph_not_visible(self) -> None:
        assert "symbols.build_usage_graph" not in self._all_visible_tools()

    def test_coverage_for_symbols_not_visible(self) -> None:
        assert "tests.coverage_for_symbols" not in self._all_visible_tools()


class TestShellCommandInjection:
    """Verify command injection via metacharacters is blocked while prefix match works."""

    def test_exact_match_passes(self) -> None:
        assert _command_matches(["python", "-m", "pytest"], ["python", "-m", "pytest"])

    def test_suffix_injection_with_semicolon_blocked(self) -> None:
        assert not _command_matches(
            ["python", "-m", "pytest", ";", "rm", "-rf", "/"],
            ["python", "-m", "pytest"],
        )

    def test_suffix_injection_with_pipe_blocked(self) -> None:
        assert not _command_matches(
            ["python", "-m", "pytest", "|", "cat", "/etc/passwd"],
            ["python", "-m", "pytest"],
        )

    def test_suffix_injection_with_dollar_blocked(self) -> None:
        assert not _command_matches(
            ["python", "-m", "pytest", "$(evil)"],
            ["python", "-m", "pytest"],
        )

    def test_suffix_injection_with_backtick_blocked(self) -> None:
        assert not _command_matches(
            ["python", "-m", "pytest", "`evil`"],
            ["python", "-m", "pytest"],
        )

    def test_extra_safe_args_pass(self) -> None:
        assert _command_matches(
            ["python", "-m", "pytest", "-v", "--tb=short"],
            ["python", "-m", "pytest"],
        )

    def test_fewer_args_blocked(self) -> None:
        assert not _command_matches(
            ["python", "-m"],
            ["python", "-m", "pytest"],
        )

    def test_different_command_blocked(self) -> None:
        assert not _command_matches(
            ["ruff", "check"],
            ["python", "-m", "pytest"],
        )

    def test_versioned_python_matches(self) -> None:
        assert _command_matches(
            ["python3.11", "-m", "pytest"],
            ["python", "-m", "pytest"],
        )

    def test_git_diff_matches(self) -> None:
        assert _command_matches(["git", "diff"], ["git", "diff"])

    def test_git_diff_staged_injection_blocked(self) -> None:
        assert not _command_matches(
            ["git", "diff", "--staged", ";", "echo", "pwned"],
            ["git", "diff"],
        )


class TestAllVisibleToolsAreRegistered:
    """Every tool in STATE_SPECS must exist in the catalog."""

    def test_all_visible_tools_registered(self) -> None:
        catalog = build_tool_catalog()
        registered = {t.name for t in catalog}
        for state, spec in STATE_SPECS.items():
            for tool_name in spec.visible_tool_names:
                assert tool_name in registered, (
                    f"Tool '{tool_name}' in {state.value} STATE_SPECS not in catalog"
                )


class TestNoHandRoutedToolSelection:
    """Tool selection must be model-driven, not hand-routed."""

    def test_semantic_gates_are_for_promotion_not_selection(self) -> None:
        """Semantic gates validate tool output for state promotion, not tool choice."""
        sm = StateMachine()
        # Gates only check promotion conditions, not which tool was called
        result = sm.evaluate_gate(
            AgentState.DISCOVER_REPO,
            artifact_ids=["art_1"],
        )
        assert result.passed is True
