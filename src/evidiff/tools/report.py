"""Evidence graph, migration dossier, risk register, and trace export tools."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.models.dossier import MigrationDossier, PatchHunkEvidence
from evidiff.models.evidence import MigrationClaim, SourceCard
from evidiff.models.impact import ImpactGraph
from evidiff.models.migration import (
    AppliedPatchHunk,
    MigrationRecipe,
    MigrationReviewVerdict,
)
from evidiff.models.rules import MigrationRule
from evidiff.models.verification import VerificationReport
from evidiff.runtime.evidence_graph import EdgeType, EvidenceGraph, GraphNode
from evidiff.runtime.paths import require_within
from evidiff.runtime.registry import AgentState, RiskLevel, SideEffect, ToolSpec


class BuildEvidenceGraphInput(BaseModel):
    source_cards: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[dict[str, Any]] = Field(default_factory=list)
    rules: list[dict[str, Any]] = Field(default_factory=list)
    impact_graph: dict[str, Any] = Field(default_factory=dict)
    recipe: dict[str, Any] = Field(default_factory=dict)
    applied_hunks: list[dict[str, Any]] = Field(default_factory=list)
    verification_report: dict[str, Any] = Field(default_factory=dict)


class BuildEvidenceGraphOutput(BaseModel):
    evidence_graph: dict[str, Any] = Field(default_factory=dict)
    complete: bool = False
    coverage: float = 0.0
    evidence_paths: dict[str, list[str]] = Field(default_factory=dict)


class WriteEvidenceGraphInput(BaseModel):
    evidence_graph: dict[str, Any] = Field(default_factory=dict)
    output_path: str = "evidence_graph.json"


class WriteEvidenceGraphOutput(BaseModel):
    written: bool = False
    path: str = ""
    node_count: int = 0
    edge_count: int = 0


class WritePrDossierInput(BaseModel):
    summary: str = ""
    dependency_change: str = ""
    accepted_sources: list[dict[str, Any]] = Field(default_factory=list)
    rejected_sources: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[dict[str, Any]] = Field(default_factory=list)
    migration_rules: list[dict[str, Any]] = Field(default_factory=list)
    impact_graph: dict[str, Any] = Field(default_factory=dict)
    recipe: dict[str, Any] = Field(default_factory=dict)
    applied_hunks: list[dict[str, Any]] = Field(default_factory=list)
    evidence_graph: dict[str, Any] = Field(default_factory=dict)
    verification_report: dict[str, Any] = Field(default_factory=dict)
    review_verdict: dict[str, Any] = Field(default_factory=dict)
    review_child_run_id: str = ""
    review_result_artifact_id: str = ""
    output_path: str = "migration_dossier.md"


class WritePrDossierOutput(BaseModel):
    written: bool = False
    path: str = ""
    risk_category: str = ""
    dossier: dict[str, Any] = Field(default_factory=dict)


def _add_unique_node(graph: EvidenceGraph, node: GraphNode) -> None:
    if graph.get_node(node.id) is None:
        graph.add_node(node)


async def build_evidence_graph(args: BuildEvidenceGraphInput) -> BuildEvidenceGraphOutput:
    """Build the real source-to-verification graph from composed tool outputs."""
    graph = EvidenceGraph()
    cards = [SourceCard(**raw) for raw in args.source_cards]
    claims = [MigrationClaim(**raw) for raw in args.claims if raw.get("accepted", True)]
    rules = [MigrationRule(**raw) for raw in args.rules]
    impact = ImpactGraph(**args.impact_graph) if args.impact_graph else ImpactGraph()
    recipe = MigrationRecipe(**args.recipe) if args.recipe else MigrationRecipe()
    hunks = [AppliedPatchHunk(**raw) for raw in args.applied_hunks]
    verification = VerificationReport(**args.verification_report) if args.verification_report else VerificationReport()

    for card in cards:
        _add_unique_node(graph, GraphNode(id=card.id, kind="source_card", label=card.title, data=card.model_dump()))
    for claim in claims:
        _add_unique_node(graph, GraphNode(id=claim.id, kind="claim", label=claim.text, data=claim.model_dump()))
        if graph.get_node(claim.source_card_id):
            graph.add_edge(claim.source_card_id, claim.id, EdgeType.SUPPORTS)
    for rule in rules:
        _add_unique_node(graph, GraphNode(id=rule.id, kind="rule", label=f"{rule.old_symbol} -> {rule.new_symbol}", data=rule.model_dump()))
        for claim_id in rule.source_claim_ids:
            if graph.get_node(claim_id):
                graph.add_edge(claim_id, rule.id, EdgeType.SUPPORTS)
    for usage in impact.usage_matches:
        _add_unique_node(graph, GraphNode(id=usage.id, kind="usage_match", label=f"{usage.file_path}:{usage.line_start}", data=usage.model_dump()))
        if graph.get_node(usage.rule_id):
            graph.add_edge(usage.rule_id, usage.id, EdgeType.MATCHES)
    for plan in recipe.hunk_plans:
        _add_unique_node(graph, GraphNode(id=plan.id, kind="patch_hunk_plan", label=plan.file_path, data=plan.model_dump()))
        for usage_id in plan.usage_match_ids:
            if graph.get_node(usage_id):
                graph.add_edge(usage_id, plan.id, EdgeType.PLANS)
    for hunk in hunks:
        _add_unique_node(graph, GraphNode(id=hunk.id, kind="patch_hunk", label=hunk.file_path, data=hunk.model_dump()))
        if graph.get_node(hunk.plan_id):
            graph.add_edge(hunk.plan_id, hunk.id, EdgeType.CHANGES)
    for result in verification.results:
        _add_unique_node(graph, GraphNode(id=result.id, kind="verification", label=result.command, data=result.model_dump()))
        for hunk_id in result.affected_hunk_ids if result.passed else []:
            if graph.get_node(hunk_id):
                graph.add_edge(hunk_id, result.id, EdgeType.VERIFIES)

    paths: dict[str, list[str]] = {}
    for hunk in hunks:
        valid, descriptions = graph.validate_applied_patch_evidence_path(hunk.id)
        paths[hunk.id] = descriptions if valid else []
    coverage = graph.compute_applied_evidence_coverage([hunk.id for hunk in hunks])
    return BuildEvidenceGraphOutput(
        evidence_graph=graph.to_dict(),
        complete=bool(hunks) and coverage == 1.0,
        coverage=coverage,
        evidence_paths=paths,
    )


async def write_evidence_graph(args: WriteEvidenceGraphInput) -> WriteEvidenceGraphOutput:
    graph = EvidenceGraph.from_dict(args.evidence_graph)
    output = require_within(Path(args.output_path), [Path.cwd()], label="Report output")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(graph.to_dict(), indent=2, default=str))
    return WriteEvidenceGraphOutput(
        written=True,
        path=str(output),
        node_count=graph.node_count(),
        edge_count=graph.edge_count(),
    )


async def write_pr_dossier(args: WritePrDossierInput) -> WritePrDossierOutput:
    """Write a per-hunk dossier; tests alone can never mark it proven."""
    output = require_within(Path(args.output_path), [Path.cwd()], label="Report output")
    output.parent.mkdir(parents=True, exist_ok=True)
    hunks = [AppliedPatchHunk(**raw) for raw in args.applied_hunks]
    verification = VerificationReport(**args.verification_report) if args.verification_report else VerificationReport()
    verdict = MigrationReviewVerdict(**args.review_verdict) if args.review_verdict else MigrationReviewVerdict()
    graph = EvidenceGraph.from_dict(args.evidence_graph) if args.evidence_graph else EvidenceGraph()

    summaries: list[PatchHunkEvidence] = []
    unresolved: list[str] = []
    for hunk in hunks:
        valid, path = graph.validate_applied_patch_evidence_path(hunk.id)
        reviewer_accepted = hunk.id in verdict.accepted_hunk_ids
        if not valid:
            unresolved.append(f"{hunk.file_path}: incomplete evidence path")
        if not reviewer_accepted:
            unresolved.append(f"{hunk.file_path}: reviewer did not accept hunk")
        summaries.append(PatchHunkEvidence(
            file_path=hunk.file_path,
            hunk_id=hunk.id,
            source_card_ids=hunk.source_card_ids,
            source_claim_ids=hunk.source_claim_ids,
            migration_rule_ids=hunk.migration_rule_ids,
            usage_match_ids=hunk.usage_match_ids,
            verification_refs=[
                result.id for result in verification.results if hunk.id in result.affected_hunk_ids
            ],
            unified_diff=hunk.unified_diff,
            evidence_path=path,
            reviewer_accepted=reviewer_accepted,
        ))

    all_paths = bool(hunks) and all(item.evidence_path for item in summaries)
    child_review_provenance = bool(
        args.review_child_run_id.startswith("child_")
        and args.review_result_artifact_id.startswith(
            f"subagent_result_{args.review_child_run_id}"
        )
    )
    review_accepted = (
        bool(hunks)
        and child_review_provenance
        and verdict.recommendation == "accept"
        and all(item.reviewer_accepted for item in summaries)
    )
    passing_hunk_ids = {
        hunk_id
        for result in verification.results
        if result.passed
        for hunk_id in result.affected_hunk_ids
    }
    verification_passed = (
        bool(hunks)
        and bool(verification.results)
        and all(hunk.id in passing_hunk_ids for hunk in hunks)
        and all(result.passed and result.exit_code == 0 for result in verification.results)
    )
    proven = all_paths and verification_passed and review_accepted
    if not verification_passed:
        unresolved.append("Verification did not pass")
    if not child_review_provenance:
        unresolved.append("Independent child reviewer result artifact is missing")
    dossier = MigrationDossier(
        summary=args.summary,
        dependency_change=args.dependency_change,
        accepted_sources=args.accepted_sources,
        rejected_sources=args.rejected_sources,
        migration_rules=args.migration_rules,
        patch_summary=summaries,
        verification_report_id=verification.id,
        review_verdict_id=verdict.id,
        unresolved_risks=sorted(set(unresolved)),
        risk_category="proven" if proven else "unproven",
    )

    lines = [
        "# Migration Dossier",
        "",
        "## Summary",
        dossier.summary,
        "",
        "## Dependency Change",
        dossier.dependency_change,
        "",
        f"## Risk Category: `{dossier.risk_category}`",
        "",
        "Passing tests are necessary but do not prove the migration without complete evidence paths and reviewer acceptance.",
        "",
        "## Source Disagreement",
        "",
    ]
    for source in args.rejected_sources:
        lines.append(f"- Rejected `{source.get('title', source.get('id', 'source'))}`: {source.get('rejection_reason', 'insufficient authority')}")
    lines.extend(["", "## Patch Provenance", ""])
    for summary in summaries:
        lines.extend([
            f"### {summary.file_path}",
            f"- Hunk: `{summary.hunk_id}`",
            f"- Sources: {', '.join(summary.source_card_ids)}",
            f"- Claims: {', '.join(summary.source_claim_ids)}",
            f"- Rules: {', '.join(summary.migration_rule_ids)}",
            f"- Usages: {', '.join(summary.usage_match_ids)}",
            f"- Verification: {', '.join(summary.verification_refs)}",
            f"- Reviewer accepted: {summary.reviewer_accepted}",
            f"- Evidence path: {'; '.join(summary.evidence_path)}",
            "",
            "```diff",
            summary.unified_diff.rstrip(),
            "```",
            "",
        ])
    if dossier.unresolved_risks:
        lines.extend(["## Unresolved Risks", ""])
        lines.extend(f"- {risk}" for risk in dossier.unresolved_risks)
    output.write_text("\n".join(lines))
    return WritePrDossierOutput(
        written=True,
        path=str(output),
        risk_category=dossier.risk_category,
        dossier=dossier.model_dump(),
    )


report_tools: list[ToolSpec] = [
    ToolSpec(name="report.build_evidence_graph", namespace="report", description="Build source-to-verification evidence graph", input_model=BuildEvidenceGraphInput, output_model=BuildEvidenceGraphOutput, side_effect=SideEffect.NONE, risk_level=RiskLevel.READ, visible_in_states=[AgentState.REVIEW, AgentState.DOSSIER]).with_impl(build_evidence_graph),
    ToolSpec(name="report.write_evidence_graph", namespace="report", description="Write validated evidence graph", input_model=WriteEvidenceGraphInput, output_model=WriteEvidenceGraphOutput, side_effect=SideEffect.ARTIFACT_WRITE, risk_level=RiskLevel.WRITE, visible_in_states=[AgentState.DOSSIER, AgentState.REVIEW]).with_impl(write_evidence_graph),
    ToolSpec(name="report.write_pr_dossier", namespace="report", description="Write PR-ready dossier with per-hunk provenance", input_model=WritePrDossierInput, output_model=WritePrDossierOutput, side_effect=SideEffect.ARTIFACT_WRITE, risk_level=RiskLevel.WRITE, visible_in_states=[AgentState.DOSSIER]).with_impl(write_pr_dossier),
]


# --- write_risk_register ---


class WriteRiskRegisterInput(BaseModel):
    decision_score: dict[str, Any] = Field(default_factory=dict)
    source_cards: list[dict[str, Any]] = Field(default_factory=list)
    migration_rules: list[dict[str, Any]] = Field(default_factory=list)
    impact_graph: dict[str, Any] = Field(default_factory=dict)
    verification_report: dict[str, Any] = Field(default_factory=dict)
    advisory: dict[str, Any] = Field(default_factory=dict)
    applied_hunks: list[dict[str, Any]] = Field(default_factory=list)
    review_verdict: dict[str, Any] = Field(default_factory=dict)
    output_path: str = "risk_register.json"


class RiskEntry(BaseModel):
    id: str = ""
    category: str = ""
    severity: str = ""
    description: str = ""
    mitigation: str = ""
    source_refs: list[str] = Field(default_factory=list)
    status: str = "open"


class WriteRiskRegisterOutput(BaseModel):
    written: bool = False
    path: str = ""
    risk_count: int = 0
    open_risks: int = 0
    risk_register: list[dict[str, Any]] = Field(default_factory=list)


async def write_risk_register(args: WriteRiskRegisterInput) -> WriteRiskRegisterOutput:
    """Produce a structured risk register from composed tool outputs.

    Consumes outputs from source extraction, rule extraction, impact analysis,
    verification, advisory check, review verdict, and decision scoring.
    Each risk entry preserves provenance references to the source tool output.
    """
    risks: list[RiskEntry] = []
    risk_id = 0

    # Risk: rejected sources
    rejected = [c for c in args.source_cards if not c.get("accepted", True)]
    for card in rejected:
        risk_id += 1
        risks.append(RiskEntry(
            id=f"risk_{risk_id:03d}",
            category="source_quality",
            severity="medium",
            description=f"Rejected source: {card.get('title', 'unknown')}",
            mitigation=f"Authority {card.get('authority_score', 0):.2f} below threshold; excluded from evidence chain",
            source_refs=[card.get("id", "")],
            status="mitigated",
        ))

    # Risk: low-confidence rules
    rules = args.migration_rules
    low_conf = [r for r in rules if r.get("confidence", 0) < 0.8]
    for rule in low_conf:
        risk_id += 1
        risks.append(RiskEntry(
            id=f"risk_{risk_id:03d}",
            category="rule_confidence",
            severity="medium",
            description=f"Low-confidence rule: {rule.get('old_symbol', '?')} -> {rule.get('new_symbol', '?')}",
            mitigation="Rule below 0.8 confidence threshold; requires manual review before patching",
            source_refs=[rule.get("id", "")],
            status="open",
        ))

    # Risk: advisory findings
    advisory = args.advisory
    if advisory.get("found"):
        severity = advisory.get("highest_severity", "unknown")
        risk_id += 1
        risks.append(RiskEntry(
            id=f"risk_{risk_id:03d}",
            category="security",
            severity=severity,
            description=f"Security advisory: {advisory.get('advisories', [{}])[0].get('title', 'unknown') if advisory.get('advisories') else 'unknown'}",
            mitigation=f"Upgrade to {advisory.get('upgrade_recommended', 'latest')} to resolve",
            source_refs=[advisory.get("source", "")],
            status="open",
        ))

    # Risk: incomplete verification
    verification = args.verification_report
    if not verification.get("passed", False):
        risk_id += 1
        risks.append(RiskEntry(
            id=f"risk_{risk_id:03d}",
            category="verification",
            severity="high",
            description="Verification did not pass or has no results",
            mitigation="Re-run verification or investigate test failures before proceeding",
            source_refs=[],
            status="open",
        ))

    # Risk: review not accepted
    verdict = args.review_verdict
    if verdict and verdict.get("recommendation") != "accept":
        risk_id += 1
        risks.append(RiskEntry(
            id=f"risk_{risk_id:03d}",
            category="review",
            severity="high",
            description=f"Reviewer recommendation: {verdict.get('recommendation', 'unknown')}",
            mitigation="Address reviewer findings before merging",
            source_refs=[],
            status="open",
        ))

    # Risk: unproven hunks
    hunks = args.applied_hunks
    if hunks and not all(h.get("verification_passed", False) for h in hunks):
        risk_id += 1
        risks.append(RiskEntry(
            id=f"risk_{risk_id:03d}",
            category="evidence_gap",
            severity="medium",
            description="One or more patch hunks lack complete verification",
            mitigation="Ensure all hunks have linked verification results",
            source_refs=[h.get("id", "") for h in hunks],
            status="open",
        ))

    open_count = sum(1 for r in risks if r.status == "open")
    output = WriteRiskRegisterOutput(
        written=True,
        path=args.output_path,
        risk_count=len(risks),
        open_risks=open_count,
        risk_register=[r.model_dump() for r in risks],
    )

    # Write file if path is provided
    try:
        out_path = require_within(Path(args.output_path), [Path.cwd()], label="Risk register output")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps([r.model_dump() for r in risks], indent=2, default=str))
    except (ValueError, OSError):
        output.written = False

    return output


# --- export_trace ---


class ExportTraceInput(BaseModel):
    events: list[dict[str, Any]] = Field(default_factory=list)
    run_id: str = ""
    output_path: str = "run_trace.json"


class ExportTraceOutput(BaseModel):
    written: bool = False
    path: str = ""
    event_count: int = 0
    tool_calls: int = 0
    duration_ms: float = 0.0


async def export_trace(args: ExportTraceInput) -> ExportTraceOutput:
    """Export run events as a structured trace file.

    Produces a JSON trace with event counts, tool call summary, and
    duration metrics. Preserves the full event sequence for offline
    inspection and replay.
    """
    events = args.events
    tool_calls = sum(1 for e in events if e.get("event_type") == "tool.call")
    tool_results = sum(1 for e in events if e.get("event_type") == "tool.result")
    errors = sum(1 for e in events if e.get("event_type") == "tool.error")

    # Compute duration from first to last event
    timestamps = [e.get("timestamp", 0) for e in events if e.get("timestamp")]
    duration = (max(timestamps) - min(timestamps)) * 1000 if len(timestamps) >= 2 else 0

    trace = {
        "run_id": args.run_id,
        "event_count": len(events),
        "tool_calls": tool_calls,
        "tool_results": tool_results,
        "errors": errors,
        "duration_ms": round(duration, 2),
        "events": events,
    }

    output = ExportTraceOutput(
        written=True,
        path=args.output_path,
        event_count=len(events),
        tool_calls=tool_calls,
        duration_ms=round(duration, 2),
    )

    try:
        out_path = require_within(Path(args.output_path), [Path.cwd()], label="Trace output")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(trace, indent=2, default=str))
    except (ValueError, OSError):
        output.written = False

    return output


report_tools.extend([
    ToolSpec(
        name="report.write_risk_register",
        namespace="report",
        description="Produce structured risk register from composed tool outputs",
        input_model=WriteRiskRegisterInput,
        output_model=WriteRiskRegisterOutput,
        side_effect=SideEffect.ARTIFACT_WRITE,
        risk_level=RiskLevel.WRITE,
        visible_in_states=[AgentState.DOSSIER, AgentState.REVIEW],
        composes_with=[
            "dependency.decision_score",
            "dependency.check_advisory",
            "tests.build_verification_report",
            "migration.review_patch_links",
        ],
    ).with_impl(write_risk_register),
    ToolSpec(
        name="report.export_trace",
        namespace="report",
        description="Export run events as a structured trace file",
        input_model=ExportTraceInput,
        output_model=ExportTraceOutput,
        side_effect=SideEffect.ARTIFACT_WRITE,
        risk_level=RiskLevel.WRITE,
        visible_in_states=[AgentState.DOSSIER, AgentState.DONE],
    ).with_impl(export_trace),
])
