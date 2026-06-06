"""Transformation plane models for planned and applied evidence-locked patches."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


def _new_id(prefix: str) -> str:
    import uuid
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class EditOperation(BaseModel):
    """Deterministic edit that must match exactly before it can be applied."""

    operation: Literal["replace_exact"] = "replace_exact"
    old_text: str = ""
    new_text: str = ""
    expected_occurrences: int = Field(default=1, ge=1)


class PatchHunkPlan(BaseModel):
    """Planned patch hunk for a single file/usage group."""

    id: str = Field(default_factory=lambda: _new_id("hunk"))
    file_path: str = ""
    usage_match_ids: list[str] = Field(default_factory=list)
    migration_rule_ids: list[str] = Field(default_factory=list)
    source_claim_ids: list[str] = Field(default_factory=list)
    source_card_ids: list[str] = Field(default_factory=list)
    edit: EditOperation | None = None
    strategy: Literal["mechanical_replace", "manual_edit", "config_update", "test_update"] = "manual_edit"
    rationale: str = ""


class AppliedPatchHunk(BaseModel):
    """A patch hunk that was actually applied to an isolated workspace."""

    id: str = Field(default_factory=lambda: _new_id("applied"))
    plan_id: str = ""
    file_path: str = ""
    before_hash: str = ""
    after_hash: str = ""
    before_excerpt: str = ""
    after_excerpt: str = ""
    unified_diff: str = ""
    usage_match_ids: list[str] = Field(default_factory=list)
    migration_rule_ids: list[str] = Field(default_factory=list)
    source_claim_ids: list[str] = Field(default_factory=list)
    source_card_ids: list[str] = Field(default_factory=list)
    verification_result_ids: list[str] = Field(default_factory=list)
    status: Literal["applied", "rejected", "failed"] = "applied"


class MigrationReviewVerdict(BaseModel):
    """Structured migration-review result consumed by the parent runtime."""

    id: str = Field(default_factory=lambda: _new_id("review"))
    accepted_hunk_ids: list[str] = Field(default_factory=list)
    rejected_hunk_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    risk_category: Literal["low", "medium", "high", "blocked"] = "blocked"
    recommendation: Literal["accept", "revise", "reject"] = "reject"
    rationale: str = ""


class MigrationRecipe(BaseModel):
    """Complete migration recipe with evidence link coverage."""

    id: str = Field(default_factory=lambda: _new_id("recipe"))
    hunk_plans: list[PatchHunkPlan] = Field(default_factory=list)
    safety_constraints: list[str] = Field(default_factory=list)
    evidence_link_coverage: float = Field(default=0.0, ge=0.0, le=1.0)

    def compute_evidence_link_coverage(
        self,
        evidence_link_counts: dict[str, int] | None = None,
    ) -> float:
        """Compute evidence_link_coverage from actual hunk plans.

        Coverage = fraction of hunk plans that have all required links:
        - at least one usage_match_id
        - at least one migration_rule_id
        - at least one source claim ID
        - at least one source card ID
        - a deterministic edit operation

        This method must be called by the runtime; the model-provided value
        is ignored.
        """
        if not self.hunk_plans:
            return 1.0
        complete = 0
        for plan in self.hunk_plans:
            has_usage = len(plan.usage_match_ids) > 0
            has_rule = len(plan.migration_rule_ids) > 0
            has_claim = len(plan.source_claim_ids) > 0
            has_source = len(plan.source_card_ids) > 0
            has_edit = plan.edit is not None and bool(plan.edit.old_text) and bool(plan.edit.new_text)
            if has_usage and has_rule and has_claim and has_source and has_edit:
                complete += 1
        return complete / len(self.hunk_plans)
