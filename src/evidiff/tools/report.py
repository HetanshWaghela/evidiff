"""Report tools: write_evidence_graph, write_pr_dossier."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.models.dossier import MigrationDossier, PatchHunkEvidence
from evidiff.models.migration import MigrationRecipe
from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel, AgentState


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
    migration_rules: list[dict[str, Any]] = Field(default_factory=list)
    impact_graph: dict[str, Any] = Field(default_factory=dict)
    recipe: dict[str, Any] = Field(default_factory=dict)
    verification_report: dict[str, Any] = Field(default_factory=dict)
    output_path: str = "migration_dossier.md"


class WritePrDossierOutput(BaseModel):
    written: bool = False
    path: str = ""
    risk_category: str = ""


async def write_evidence_graph(args: WriteEvidenceGraphInput) -> WriteEvidenceGraphOutput:
    """Write evidence graph to file."""
    output = Path(args.output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    import json
    output.write_text(json.dumps(args.evidence_graph, indent=2, default=str))

    node_count = len(args.evidence_graph.get("nodes", []))
    edge_count = len(args.evidence_graph.get("edges", []))

    return WriteEvidenceGraphOutput(
        written=True,
        path=str(output),
        node_count=node_count,
        edge_count=edge_count,
    )


async def write_pr_dossier(args: WritePrDossierInput) -> WritePrDossierOutput:
    """Write PR-ready migration dossier."""
    output = Path(args.output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    recipe = MigrationRecipe(**args.recipe) if args.recipe else MigrationRecipe()
    coverage = recipe.compute_evidence_link_coverage()
    risk = "proven" if coverage == 1.0 and args.verification_report.get("passed", False) else "unproven"

    # Build patch summary with evidence links
    patch_summary = []
    for plan in recipe.hunk_plans:
        patch_summary.append(PatchHunkEvidence(
            file_path=plan.file_path,
            hunk_id=plan.id,
            source_card_ids=[],
            migration_rule_ids=plan.migration_rule_ids,
            usage_match_ids=plan.usage_match_ids,
            verification_refs=[],
        ))

    dossier = MigrationDossier(
        summary=args.summary,
        dependency_change=args.dependency_change,
        accepted_sources=args.accepted_sources,
        migration_rules=args.migration_rules,
        impact_graph_artifact_id="",
        patch_summary=patch_summary,
        verification_report_id="",
        unresolved_risks=[],
        risk_category=risk,
    )

    # Write markdown
    lines = [
        "# Migration Dossier",
        "",
        "## Summary",
        f"{dossier.summary}",
        "",
        "## Dependency Change",
        f"{dossier.dependency_change}",
        "",
        f"## Risk Category: `{dossier.risk_category}`",
        "",
        f"## Evidence Coverage: {coverage:.0%}",
        "",
        "## Patch Summary",
        "",
    ]

    for ps in patch_summary:
        lines.append(f"### {ps.file_path}")
        lines.append(f"- Hunk: {ps.hunk_id}")
        lines.append(f"- Rules: {', '.join(ps.migration_rule_ids)}")
        lines.append(f"- Usage matches: {', '.join(ps.usage_match_ids)}")
        lines.append("")

    if dossier.unresolved_risks:
        lines.append("## Unresolved Risks")
        for risk in dossier.unresolved_risks:
            lines.append(f"- {risk}")
        lines.append("")

    output.write_text("\n".join(lines))

    return WritePrDossierOutput(
        written=True,
        path=str(output),
        risk_category=risk,
    )


report_tools: list[ToolSpec] = [
    ToolSpec(
        name="report.write_evidence_graph",
        namespace="report",
        description="Write evidence graph to file",
        input_model=WriteEvidenceGraphInput,
        output_model=WriteEvidenceGraphOutput,
        side_effect=SideEffect.ARTIFACT_WRITE,
        risk_level=RiskLevel.WRITE,
        visible_in_states=[AgentState.DOSSIER, AgentState.REVIEW],
    ).with_impl(write_evidence_graph),
    ToolSpec(
        name="report.write_pr_dossier",
        namespace="report",
        description="Write PR-ready migration dossier with evidence links",
        input_model=WritePrDossierInput,
        output_model=WritePrDossierOutput,
        side_effect=SideEffect.ARTIFACT_WRITE,
        risk_level=RiskLevel.WRITE,
        visible_in_states=[AgentState.DOSSIER],
    ).with_impl(write_pr_dossier),
]
