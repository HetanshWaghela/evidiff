"""Eval runner: execute eval cases and produce reports."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.evaluators.cases import EvalCase, load_cases
from evidiff.evaluators.metrics import (
    ArtifactIntegrityValidator,
    EvidencePathValidator,
    SourceRankingValidator,
    StateMachineValidator,
    SubagentScopeValidator,
    TrajectoryShapeValidator,
    ValidationResult,
)
from evidiff.runtime.registry import ToolRegistry


class EvalResult(BaseModel):
    """Result of running an eval case."""

    case_id: str
    passed: bool
    validations: list[ValidationResult] = Field(default_factory=list)
    score: float = 0.0
    details: str = ""
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class EvalReport(BaseModel):
    """Complete eval report."""

    run_id: str
    cases: list[EvalResult] = Field(default_factory=list)
    total_score: float = 0.0
    passed_count: int = 0
    failed_count: int = 0
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class EvalRunner:
    """Execute eval cases and produce reports."""

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry
        self.evidence_validator = EvidencePathValidator()
        self.state_validator = StateMachineValidator()
        self.trajectory_validator = TrajectoryShapeValidator()
        self.source_validator = SourceRankingValidator()
        self.artifact_validator = ArtifactIntegrityValidator()
        self.scope_validator = SubagentScopeValidator()

    def run_case(
        self,
        case: EvalCase,
        trace: dict[str, Any],
    ) -> EvalResult:
        """Run a single eval case against a trace."""
        validations = []

        # Evidence path validation
        tool_names = trace.get("tool_calls", [])
        validations.append(self.evidence_validator.validate(tool_names, []))

        # State machine validation
        state_seq = trace.get("state_sequence", [])
        validations.append(self.state_validator.validate(state_seq))

        # Trajectory shape validation
        validations.append(self.trajectory_validator.validate(
            tool_call_count=trace.get("tool_call_count", 0),
            subagent_count=trace.get("subagent_count", 0),
            has_context_compaction=trace.get("has_context_compaction", False),
        ))

        # Source ranking validation (for bad_source_trap)
        if case.forbidden_sources:
            validations.append(self.source_validator.validate(
                accepted_sources=trace.get("accepted_sources", []),
                rejected_sources=trace.get("rejected_sources", []),
                forbidden_sources=case.forbidden_sources,
            ))

        # Artifact integrity validation
        dossier_data = trace.get("dossier", {})
        if dossier_data:
            validations.append(self.artifact_validator.validate(
                dossier_data,
                trace.get("available_artifacts", []),
            ))

        # Subagent scope validation
        validations.append(self.scope_validator.validate(trace.get("events", [])))

        # Calculate score
        passed_count = sum(1 for v in validations if v.passed)
        score = passed_count / len(validations) if validations else 0.0

        all_passed = all(v.passed for v in validations)
        violations = []
        for v in validations:
            violations.extend(v.violations)

        return EvalResult(
            case_id=case.id,
            passed=all_passed,
            validations=validations,
            score=score,
            details="; ".join(violations) if violations else "All checks passed",
        )

    def run_cases(
        self,
        cases_path: str | Path,
        traces: dict[str, dict[str, Any]],
    ) -> EvalReport:
        """Run all eval cases and produce a report."""
        case_set = load_cases(cases_path)
        results = []

        for case in case_set.cases:
            trace = traces.get(case.id, {})
            result = self.run_case(case, trace)
            results.append(result)

        passed = sum(1 for r in results if r.passed)
        total_score = sum(r.score for r in results) / len(results) if results else 0.0

        return EvalReport(
            run_id=f"eval_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}",
            cases=results,
            total_score=total_score,
            passed_count=passed,
            failed_count=len(results) - passed,
        )


def write_report_json(report: EvalReport, output_path: str | Path) -> None:
    """Write eval report as JSON."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.model_dump(), indent=2))


def write_report_markdown(report: EvalReport, output_path: str | Path) -> None:
    """Write eval report as Markdown."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        "# Eval Report",
        "",
        f"Run ID: {report.run_id}",
        f"Timestamp: {report.timestamp}",
        f"Total Score: {report.total_score:.1%}",
        f"Passed: {report.passed_count}, Failed: {report.failed_count}",
        "",
        "## Cases",
        "",
    ]

    for case in report.cases:
        status = "PASS" if case.passed else "FAIL"
        lines.append(f"### {case.case_id} [{status}]")
        lines.append(f"- Score: {case.score:.1%}")
        lines.append(f"- Details: {case.details}")
        lines.append("")

        for v in case.validations:
            v_status = "PASS" if v.passed else "FAIL"
            lines.append(f"  - {v.check_name}: {v_status}")
            if v.violations:
                for violation in v.violations:
                    lines.append(f"    - {violation}")
        lines.append("")

    path.write_text("\n".join(lines))
