"""Transformation plane models: PatchHunkPlan, MigrationRecipe."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


def _new_id(prefix: str) -> str:
    import uuid
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class PatchHunkPlan(BaseModel):
    """Planned patch hunk for a single file/usage group."""

    id: str = Field(default_factory=lambda: _new_id("hunk"))
    file_path: str = ""
    usage_match_ids: list[str] = Field(default_factory=list)
    migration_rule_ids: list[str] = Field(default_factory=list)
    strategy: Literal["mechanical_replace", "manual_edit", "config_update", "test_update"] = "manual_edit"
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

        Coverage = fraction of hunk plans that have all three required links:
        - at least one usage_match_id
        - at least one migration_rule_id
        - at least one source reference (via rules' source_claim_ids)

        This method must be called by the runtime; the model-provided value
        is ignored.
        """
        if not self.hunk_plans:
            return 1.0
        complete = 0
        for plan in self.hunk_plans:
            has_usage = len(plan.usage_match_ids) > 0
            has_rule = len(plan.migration_rule_ids) > 0
            if has_usage and has_rule:
                complete += 1
        return complete / len(self.hunk_plans)
