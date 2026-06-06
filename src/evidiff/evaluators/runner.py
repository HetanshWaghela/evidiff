"""Eval runner: execute eval cases and produce reports."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.evaluators.cases import EvalCase, load_cases
from evidiff.evaluators.metrics import (
    AppliedPatchValidator,
    ArtifactIntegrityValidator,
    ChildResultValidator,
    EvidencePathValidator,
    ExpectedOutcomeValidator,
    SourceRankingValidator,
    StateMachineValidator,
    SubagentScopeValidator,
    ToolVisibilityValidator,
    TrajectoryShapeValidator,
    ValidationResult,
    VerificationValidator,
)
from evidiff.runtime.registry import ToolRegistry


def _event_dict(event: Any) -> dict[str, Any]:
    if isinstance(event, dict):
        return event
    if hasattr(event, "model_dump"):
        return event.model_dump()
    return {}


def _tool_outputs(
    events: list[Any], parent_run_id: str | None = None
) -> dict[str, dict[str, Any]]:
    """Collect the latest structured output for each tool from trace events."""
    outputs: dict[str, dict[str, Any]] = {}
    for event in events:
        data = _event_dict(event)
        event_type = data.get("event_type")
        event_type = getattr(event_type, "value", event_type)
        if parent_run_id and data.get("run_id") != parent_run_id:
            continue
        output = data.get("result", {}).get("output")
        if event_type == "tool.result" and isinstance(output, dict):
            outputs[str(data.get("tool_name", ""))] = output
    return outputs


def _normalise_trace(trace: dict[str, Any]) -> dict[str, Any]:
    """Derive proof objects from tool-result events without overriding explicit data."""
    normalised = dict(trace)
    events = normalised.get("events", [])
    parent_run_id = normalised.get("run_id")
    outputs = _tool_outputs(events, parent_run_id)

    rank_output = outputs.get("research.rank_sources", {})
    rules_output = outputs.get("migration.extract_rules", {})
    impact_output = outputs.get("migration.build_impact_graph", {})
    apply_output = outputs.get("migration.apply_recipe", {})
    verification_output = outputs.get("tests.build_verification_report", {})
    graph_output = outputs.get("report.build_evidence_graph", {})
    dossier_output = outputs.get("report.write_pr_dossier", {})

    derived = {
        "accepted_sources": rank_output.get("accepted", []),
        "rejected_sources": rank_output.get("rejected", []),
        "migration_rules": rules_output.get("rules", []),
        "usage_matches": impact_output.get("impact_graph", {}).get("usage_matches", []),
        "changed_files": apply_output.get("files_changed", []),
        "applied_patch": apply_output,
        "verification_report": verification_output.get("verification_report", {}),
        "evidence_graph": graph_output.get("evidence_graph", {}),
        "dossier": dossier_output.get("dossier", {}),
    }
    explicit_verification = normalised.get("verification_report")
    for key, value in derived.items():
        if outputs and value:
            normalised[key] = value
    if (
        isinstance(explicit_verification, dict)
        and explicit_verification
        and verification_output
        and explicit_verification != derived["verification_report"]
    ):
        normalised["verification_report"] = {
            **derived["verification_report"],
            "hardcoded": True,
        }

    dossier = normalised.get("dossier", {})
    if "risk_category" not in normalised and isinstance(dossier, dict):
        risk_category = dossier.get("risk_category") or dossier_output.get("risk_category")
        if risk_category:
            normalised["risk_category"] = risk_category
    elif dossier_output:
        normalised["risk_category"] = dossier_output.get("risk_category", "")

    if events and parent_run_id:
        parent_events = [
            _event_dict(event)
            for event in events
            if not parent_run_id or _event_dict(event).get("run_id") == parent_run_id
        ]
        tool_calls = [
            event for event in parent_events
            if getattr(event.get("event_type"), "value", event.get("event_type")) == "tool.call"
        ]
        normalised["tool_calls"] = [
            str(event.get("tool_name", "")) for event in tool_calls
        ]
        normalised["tool_call_count"] = len(tool_calls)
        normalised["subagent_count"] = sum(
            1 for event in tool_calls
            if str(event.get("tool_name", "")).startswith("subagents.spawn")
        )
        normalised["has_context_compaction"] = any(
            getattr(event.get("event_type"), "value", event.get("event_type"))
            == "context.compacted"
            for event in parent_events
        )

    child_results: list[dict[str, Any]] = []
    child_events: dict[str, list[dict[str, Any]]] = {}
    for tool_name, output in outputs.items():
        if not tool_name.startswith("subagents.spawn"):
            continue
        envelope = output.get("envelope")
        result = output.get("result")
        if not isinstance(envelope, dict):
            continue
        child_results.append(envelope)
        child_id = envelope.get("child_run_id")
        executions = result.get("tool_executions", []) if isinstance(result, dict) else []
        if child_id and isinstance(executions, list):
            child_events[str(child_id)] = [
                {
                    "event_type": "tool.call",
                    "run_id": child_id,
                    "parent_run_id": envelope.get("parent_run_id"),
                    "tool_name": execution.get("tool_name"),
                }
                for execution in executions
                if isinstance(execution, dict) and execution.get("tool_name")
            ]
    if "child_results" not in normalised and child_results:
        normalised["child_results"] = child_results
    if "child_events" not in normalised and child_events:
        normalised["child_events"] = child_events

    manifest = normalised.get("artifact_manifest")
    if "available_artifacts" not in normalised and isinstance(manifest, dict):
        artifacts = manifest.get("artifacts", manifest)
        normalised["available_artifacts"] = _materialise_artifacts(
            artifacts,
            artifact_root=normalised.get("artifact_root"),
            dossier_path=normalised.get("dossier_path"),
        )

    return normalised


def _materialise_artifacts(
    artifacts: Any,
    *,
    artifact_root: Any = None,
    dossier_path: Any = None,
) -> Any:
    """Add actual file hashes for manifest entries without reading outside the run root."""
    if not isinstance(artifacts, dict):
        return artifacts

    root_value = artifact_root
    if not root_value and isinstance(dossier_path, str) and dossier_path:
        root_value = str(Path(dossier_path).parent)
    if not isinstance(root_value, str) or not root_value:
        return artifacts

    root = Path(root_value).resolve()
    materialised: dict[str, Any] = {}
    for artifact_id, raw_metadata in artifacts.items():
        metadata = dict(raw_metadata) if isinstance(raw_metadata, dict) else {}
        relative_path = metadata.get("path")
        if not isinstance(relative_path, str) or not relative_path:
            materialised[str(artifact_id)] = metadata
            continue
        target = (root / relative_path).resolve()
        if not target.is_relative_to(root):
            metadata["path_escape"] = True
        elif not target.is_file():
            metadata["file_missing"] = True
        else:
            metadata["actual_hash"] = hashlib.sha256(target.read_bytes()).hexdigest()
        materialised[str(artifact_id)] = metadata
    return materialised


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
        self.visibility_validator = ToolVisibilityValidator(registry)
        self.trajectory_validator = TrajectoryShapeValidator()
        self.source_validator = SourceRankingValidator()
        self.artifact_validator = ArtifactIntegrityValidator()
        self.scope_validator = SubagentScopeValidator()
        self.patch_validator = AppliedPatchValidator()
        self.verification_validator = VerificationValidator()
        self.child_result_validator = ChildResultValidator()
        self.outcome_validator = ExpectedOutcomeValidator()

    def run_case(
        self,
        case: EvalCase,
        trace: dict[str, Any],
    ) -> EvalResult:
        """Run a single eval case against a trace."""
        trace = _normalise_trace(trace)
        validations: list[ValidationResult] = []
        events = trace.get("events", [])
        tool_names = trace.get("tool_calls", [])
        state_seq = trace.get("state_sequence", [])
        requires_migration_proof = (
            case.expected_risk_category == "proven"
            or bool(case.expected_changed_files)
        )
        has_patch_output = bool(trace.get("applied_patch"))
        has_graph_output = bool(trace.get("evidence_graph"))
        has_verification_output = bool(trace.get("verification_report"))
        requires_evidence_validation = (
            requires_migration_proof or has_patch_output or has_graph_output
        )

        # Evidence path validation
        validations.append(self.evidence_validator.validate(
            tool_names,
            events,
            evidence_graph=trace.get("evidence_graph"),
            applied_patch=trace.get("applied_patch"),
            require_full_path=requires_evidence_validation,
        ))

        # State machine validation
        validations.append(self.state_validator.validate(state_seq))

        # Tool calls must be backed by model-visible tool metadata.
        validations.append(self.visibility_validator.validate(
            state_seq,
            tool_names,
            events=events,
            require_event_data=True,
        ))

        # The long-horizon requirement applies to the submission-core migration.
        if requires_migration_proof:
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
        validations.append(self.artifact_validator.validate(
            dossier_data,
            trace.get("available_artifacts", []),
            reference_data={
                "accepted_sources": trace.get("accepted_sources", []),
                "rejected_sources": trace.get("rejected_sources", []),
                "evidence_graph": trace.get("evidence_graph", {}),
                "applied_patch": trace.get("applied_patch", {}),
                "verification_report": trace.get("verification_report", {}),
                "child_results": trace.get("child_results", []),
                "events": events,
            },
        ))

        # Subagent scope validation
        validations.append(self.scope_validator.validate(
            events,
            child_events=trace.get("child_events", trace.get("subagents", [])),
        ))

        # Submission-core cases must contain real patch, verification, and child results.
        if requires_migration_proof or has_patch_output:
            validations.append(self.patch_validator.validate(
                trace.get("applied_patch", {}),
                expected_changed_files=case.expected_changed_files,
            ))
        if requires_migration_proof or has_verification_output:
            validations.append(self.verification_validator.validate(
                trace.get("verification_report", {}),
                require_passed=case.expected_risk_category == "proven",
                events=events,
                require_event_provenance=True,
            ))
        if requires_migration_proof or trace.get("subagent_count", 0):
            validations.append(self.child_result_validator.validate(
                events,
                trace.get("child_results", []),
                require_results=True,
                expected_count=trace.get("subagent_count", 0),
            ))

        validations.append(self.outcome_validator.validate(
            expected_sources=case.expected_sources,
            expected_rules=case.expected_rules,
            expected_usage_matches=case.expected_usage_matches,
            expected_changed_files=case.expected_changed_files,
            expected_risk_category=case.expected_risk_category,
            trace=trace,
        ))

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
