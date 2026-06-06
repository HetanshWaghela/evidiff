"""Evidiff domain models: evidence, dependency, impact, migration, verification, dossier."""

from evidiff.models.dossier import MigrationDossier, PatchHunkEvidence
from evidiff.models.evidence import MigrationClaim, RejectedSource, SourceCard
from evidiff.models.impact import (
    ImpactEdge,
    ImpactGraph,
    ImpactNode,
    TestTarget,
    UsageMatch,
)
from evidiff.models.migration import MigrationRecipe, PatchHunkPlan
from evidiff.models.rules import MigrationRule
from evidiff.models.verification import (
    CommandResult,
    StaticCheckResult,
    TestFailure,
    VerificationReport,
)

__all__ = [
    "CommandResult",
    "ImpactEdge",
    "ImpactGraph",
    "ImpactNode",
    "MigrationClaim",
    "MigrationDossier",
    "MigrationRecipe",
    "MigrationRule",
    "PatchHunkEvidence",
    "PatchHunkPlan",
    "RejectedSource",
    "SourceCard",
    "StaticCheckResult",
    "TestFailure",
    "TestTarget",
    "UsageMatch",
    "VerificationReport",
]
