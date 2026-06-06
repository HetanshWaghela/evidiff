"""Dossier plane models: PatchHunkEvidence, MigrationDossier."""

from __future__ import annotations

from pydantic import BaseModel, Field


def _new_id(prefix: str) -> str:
    import uuid
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class PatchHunkEvidence(BaseModel):
    """Evidence links for a single patch hunk in the dossier."""

    file_path: str = ""
    hunk_id: str = ""
    source_card_ids: list[str] = Field(default_factory=list)
    source_claim_ids: list[str] = Field(default_factory=list)
    migration_rule_ids: list[str] = Field(default_factory=list)
    usage_match_ids: list[str] = Field(default_factory=list)
    verification_refs: list[str] = Field(default_factory=list)
    unified_diff: str = ""
    evidence_path: list[str] = Field(default_factory=list)
    reviewer_accepted: bool = False


class MigrationDossier(BaseModel):
    """PR-ready migration dossier with full evidence trail."""

    id: str = Field(default_factory=lambda: _new_id("dossier"))
    summary: str = ""
    dependency_change: str = ""
    accepted_sources: list[dict] = Field(default_factory=list)
    migration_rules: list[dict] = Field(default_factory=list)
    impact_graph_artifact_id: str = ""
    patch_summary: list[PatchHunkEvidence] = Field(default_factory=list)
    verification_report_id: str = ""
    review_verdict_id: str = ""
    rejected_sources: list[dict] = Field(default_factory=list)
    unresolved_risks: list[str] = Field(default_factory=list)
    risk_category: str = "unproven"
