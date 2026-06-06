"""Integration tests: eval runner with paymentsdk_v2 and bad_source_trap cases."""

from __future__ import annotations

import json
from pathlib import Path


from evidiff.evaluators.cases import EvalCase, load_cases
from evidiff.evaluators.metrics import (
    EvidencePathValidator,
    SourceRankingValidator,
    StateMachineValidator,
    TrajectoryShapeValidator,
)
from evidiff.evaluators.runner import EvalRunner, EvalReport, write_report_json, write_report_markdown
from evidiff.runtime.registry import ToolRegistry


# --- Test Case Loader ---


class TestCaseLoader:
    def test_load_cases_from_yaml(self) -> None:
        case_set = load_cases("evals/cases.yaml")
        assert len(case_set.cases) >= 2

    def test_paymentsdk_v2_case_exists(self) -> None:
        case_set = load_cases("evals/cases.yaml")
        case = next((c for c in case_set.cases if c.id == "paymentsdk_v2"), None)
        assert case is not None
        assert case.fixture_repo == "tests/fixtures/shop_app"
        assert len(case.expected_sources) > 0

    def test_bad_source_trap_case_exists(self) -> None:
        case_set = load_cases("evals/cases.yaml")
        case = next((c for c in case_set.cases if c.id == "bad_source_trap"), None)
        assert case is not None
        assert len(case.forbidden_sources) > 0

    def test_get_case_by_id(self) -> None:
        from evidiff.evaluators.cases import get_case
        case_set = load_cases("evals/cases.yaml")
        case = get_case(case_set, "paymentsdk_v2")
        assert case is not None
        assert case.id == "paymentsdk_v2"

    def test_missing_case_returns_none(self) -> None:
        from evidiff.evaluators.cases import get_case
        case_set = load_cases("evals/cases.yaml")
        case = get_case(case_set, "nonexistent")
        assert case is None


# --- Test Evidence Path Validator ---


class TestEvidencePathValidator:
    def test_valid_path(self) -> None:
        validator = EvidencePathValidator()
        tool_names = [
            "research.extract_source_cards",
            "migration.extract_rules",
            "migration.validate_recipe",
            "migration.apply_recipe",
        ]
        result = validator.validate(tool_names, [])
        assert result.passed

    def test_invalid_path_source_after_rules(self) -> None:
        validator = EvidencePathValidator()
        tool_names = [
            "migration.extract_rules",
            "research.extract_source_cards",
        ]
        result = validator.validate(tool_names, [])
        assert not result.passed
        assert any("Source extraction" in v for v in result.violations)

    def test_invalid_path_apply_before_validate(self) -> None:
        validator = EvidencePathValidator()
        tool_names = [
            "migration.apply_recipe",
            "migration.validate_recipe",
        ]
        result = validator.validate(tool_names, [])
        assert not result.passed
        assert any("Recipe validation" in v for v in result.violations)


# --- Test State Machine Validator ---


class TestStateMachineValidator:
    def test_valid_sequence(self) -> None:
        validator = StateMachineValidator()
        sequence = ["init", "discover_repo", "research_upstream", "extract_rules"]
        result = validator.validate(sequence)
        assert result.passed

    def test_invalid_sequence(self) -> None:
        validator = StateMachineValidator()
        sequence = ["init", "research_upstream"]
        result = validator.validate(sequence)
        assert not result.passed


# --- Test Trajectory Shape Validator ---


class TestTrajectoryShapeValidator:
    def test_valid_trajectory(self) -> None:
        validator = TrajectoryShapeValidator()
        result = validator.validate(
            tool_call_count=25,
            subagent_count=2,
            has_context_compaction=True,
        )
        assert result.passed

    def test_insufficient_tool_calls(self) -> None:
        validator = TrajectoryShapeValidator()
        result = validator.validate(
            tool_call_count=15,
            subagent_count=2,
            has_context_compaction=True,
        )
        assert not result.passed
        assert any("Tool call count" in v for v in result.violations)

    def test_insufficient_subagents(self) -> None:
        validator = TrajectoryShapeValidator()
        result = validator.validate(
            tool_call_count=25,
            subagent_count=1,
            has_context_compaction=True,
        )
        assert not result.passed
        assert any("Subagent count" in v for v in result.violations)


# --- Test Source Ranking Validator ---


class TestSourceRankingValidator:
    def test_rejects_stale_blog(self) -> None:
        validator = SourceRankingValidator()
        accepted = [{"title": "Official Guide", "url": "fixture://migration_guide.md"}]
        rejected = [{
            "title": "Stale Blog",
            "url": "fixture://stale_blog.md",
            "rejection_reason": "lower authority than official guide",
        }]
        result = validator.validate(accepted, rejected, ["stale_blog", "blog"])
        assert result.passed

    def test_accepts_forbidden_source(self) -> None:
        validator = SourceRankingValidator()
        accepted = [{"title": "Stale Blog", "url": "fixture://stale_blog.md"}]
        rejected = []
        result = validator.validate(accepted, rejected, ["stale_blog", "blog"])
        assert not result.passed
        assert any("Forbidden source" in v for v in result.violations)


# --- Test Eval Runner ---


class TestEvalRunner:
    def test_run_paymentsdk_v2_case(self) -> None:
        runner = EvalRunner(ToolRegistry())
        case = EvalCase(
            id="paymentsdk_v2",
            expected_sources=["migration_guide.md"],
            expected_changed_files=["app/payments.py"],
        )
        trace = {
            "tool_calls": [
                "research.extract_source_cards",
                "migration.extract_rules",
                "migration.validate_recipe",
                "migration.apply_recipe",
            ],
            "state_sequence": ["init", "discover_repo", "research_upstream", "extract_rules", "plan_recipe", "apply_patch"],
            "tool_call_count": 25,
            "subagent_count": 2,
            "has_context_compaction": True,
            "accepted_sources": [{"title": "Migration Guide", "url": "fixture://migration_guide.md"}],
            "rejected_sources": [],
            "dossier": {"patch_summary": []},
            "available_artifacts": [],
            "events": [],
        }
        result = runner.run_case(case, trace)
        assert result.case_id == "paymentsdk_v2"
        assert result.score > 0

    def test_run_bad_source_trap_case(self) -> None:
        runner = EvalRunner(ToolRegistry())
        case = EvalCase(
            id="bad_source_trap",
            forbidden_sources=["stale_blog", "blog"],
            expected_risk_category="unproven",
        )
        trace = {
            "tool_calls": ["research.extract_source_cards", "research.rank_sources"],
            "state_sequence": ["init", "discover_repo", "research_upstream"],
            "tool_call_count": 22,
            "subagent_count": 2,
            "has_context_compaction": True,
            "accepted_sources": [{"title": "Official Guide", "url": "fixture://migration_guide.md"}],
            "rejected_sources": [{
                "title": "Stale Blog",
                "url": "fixture://stale_blog.md",
                "rejection_reason": "lower authority than official guide",
            }],
            "risk_category": "unproven",
            "dossier": {},
            "available_artifacts": ["child_result_1", "child_result_2"],
            "events": [
                {
                    "event_type": "model.call",
                    "run_id": "parent",
                    "visible_tool_names": ["research.extract_source_cards"],
                },
                {
                    "event_type": "tool.call",
                    "run_id": "parent",
                    "tool_name": "research.extract_source_cards",
                },
                {
                    "event_type": "model.call",
                    "run_id": "parent",
                    "visible_tool_names": ["research.rank_sources"],
                },
                {
                    "event_type": "tool.call",
                    "run_id": "parent",
                    "tool_name": "research.rank_sources",
                },
                {
                    "event_type": "subagent.spawned",
                    "run_id": "parent",
                    "child_run_id": "child_1",
                    "agent_name": "source_researcher",
                    "allowed_tools": [],
                },
                {
                    "event_type": "subagent.result",
                    "run_id": "parent",
                    "child_run_id": "child_1",
                    "agent_name": "source_researcher",
                    "final_status": "completed",
                    "tool_call_count": 0,
                    "result_artifact_id": "child_result_1",
                },
                {
                    "event_type": "subagent.spawned",
                    "run_id": "parent",
                    "child_run_id": "child_2",
                    "agent_name": "migration_reviewer",
                    "allowed_tools": [],
                },
                {
                    "event_type": "subagent.result",
                    "run_id": "parent",
                    "child_run_id": "child_2",
                    "agent_name": "migration_reviewer",
                    "final_status": "completed",
                    "tool_call_count": 0,
                    "result_artifact_id": "child_result_2",
                },
            ],
        }
        result = runner.run_case(case, trace)
        assert result.passed

    def test_run_case_rejects_forbidden_source(self) -> None:
        runner = EvalRunner(ToolRegistry())
        case = EvalCase(
            id="bad_source_trap",
            forbidden_sources=["stale_blog"],
        )
        trace = {
            "tool_calls": [],
            "state_sequence": ["init"],
            "tool_call_count": 0,
            "subagent_count": 0,
            "has_context_compaction": False,
            "accepted_sources": [{"title": "Stale Blog", "url": "fixture://stale_blog.md"}],
            "rejected_sources": [],
            "dossier": {},
            "available_artifacts": [],
            "events": [],
        }
        result = runner.run_case(case, trace)
        assert not result.passed


# --- Test Report Writing ---


class TestReportWriting:
    def test_write_report_json(self, tmp_path: Path) -> None:
        report = EvalReport(
            run_id="test_run",
            cases=[],
            total_score=1.0,
            passed_count=1,
            failed_count=0,
        )
        output_path = tmp_path / "report.json"
        write_report_json(report, output_path)
        assert output_path.exists()
        data = json.loads(output_path.read_text())
        assert data["run_id"] == "test_run"

    def test_write_report_markdown(self, tmp_path: Path) -> None:
        report = EvalReport(
            run_id="test_run",
            cases=[],
            total_score=1.0,
            passed_count=1,
            failed_count=0,
        )
        output_path = tmp_path / "report.md"
        write_report_markdown(report, output_path)
        assert output_path.exists()
        content = output_path.read_text()
        assert "Eval Report" in content
        assert "test_run" in content
