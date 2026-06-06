"""Tests for all domain models: SourceCard, MigrationClaim, MigrationRule, etc."""

from __future__ import annotations

import pytest

from evidiff.models.evidence import MigrationClaim, RejectedSource, SourceCard
from evidiff.models.rules import MigrationRule
from evidiff.models.impact import UsageMatch, ImpactGraph, ImpactNode, ImpactEdge
from evidiff.models.migration import EditOperation, PatchHunkPlan, MigrationRecipe
from evidiff.models.verification import (
    TestFailure, VerificationReport,
)
from evidiff.models.dossier import PatchHunkEvidence, MigrationDossier


class TestSourceCard:
    def test_defaults(self) -> None:
        card = SourceCard()
        assert card.id.startswith("src_")
        assert card.authority_score == 0.5
        assert card.source_type == "fixture"

    def test_custom_values(self) -> None:
        card = SourceCard(
            id="src_001",
            url="https://example.com",
            title="Migration Guide",
            source_type="official_docs",
            authority_score=0.9,
            recency_score=0.8,
            claims=["charge renamed"],
        )
        assert card.authority_score == 0.9
        assert len(card.claims) == 1

    def test_authority_score_bounds(self) -> None:
        with pytest.raises(Exception):
            SourceCard(authority_score=1.5)
        with pytest.raises(Exception):
            SourceCard(authority_score=-0.1)


class TestMigrationClaim:
    def test_defaults(self) -> None:
        claim = MigrationClaim()
        assert claim.id.startswith("claim_")
        assert claim.confidence == 0.5

    def test_custom(self) -> None:
        claim = MigrationClaim(
            text="charge() renamed",
            source_card_id="src_001",
            quote="charge -> charges.create",
            confidence=0.9,
        )
        assert claim.source_card_id == "src_001"


class TestMigrationRule:
    def test_defaults(self) -> None:
        rule = MigrationRule()
        assert rule.id.startswith("rule_")
        assert rule.kind == "renamed_api"

    def test_with_claims(self) -> None:
        rule = MigrationRule(
            kind="renamed_api",
            old_symbol="paymentsdk.charge",
            new_symbol="PaymentClient.charges.create",
            source_claim_ids=["claim_001", "claim_002"],
            confidence=0.95,
        )
        assert len(rule.source_claim_ids) == 2
        assert rule.confidence == 0.95

    def test_requires_source_claims_semantically(self) -> None:
        """Rule with no source claims is valid syntactically but should be flagged."""
        rule = MigrationRule(source_claim_ids=[])
        assert rule.source_claim_ids == []


class TestUsageMatch:
    def test_defaults(self) -> None:
        match = UsageMatch()
        assert match.id.startswith("usage_")
        assert match.match_kind == "call"

    def test_import_match(self) -> None:
        match = UsageMatch(
            rule_id="rule_001",
            file_path="app/payments.py",
            line_start=1,
            line_end=1,
            symbol="paymentsdk.charge",
            match_kind="import",
            confidence=0.9,
        )
        assert match.file_path == "app/payments.py"


class TestImpactGraph:
    def test_empty_graph(self) -> None:
        graph = ImpactGraph()
        assert len(graph.nodes) == 0
        assert len(graph.edges) == 0

    def test_with_nodes_and_edges(self) -> None:
        n1 = ImpactNode(id="n1", kind="file", label="payments.py")
        n2 = ImpactNode(id="n2", kind="symbol", label="charge")
        e = ImpactEdge(id="e1", source_id="n1", target_id="n2", kind="contains")
        graph = ImpactGraph(nodes=[n1, n2], edges=[e])
        assert len(graph.nodes) == 2
        assert len(graph.edges) == 1


class TestPatchHunkPlan:
    def test_defaults(self) -> None:
        plan = PatchHunkPlan()
        assert plan.id.startswith("hunk_")
        assert plan.strategy == "manual_edit"

    def test_with_links(self) -> None:
        plan = PatchHunkPlan(
            file_path="app/payments.py",
            usage_match_ids=["usage_001"],
            migration_rule_ids=["rule_001"],
            strategy="mechanical_replace",
        )
        assert len(plan.usage_match_ids) == 1


class TestMigrationRecipe:
    def test_empty_recipe_coverage(self) -> None:
        recipe = MigrationRecipe()
        assert recipe.compute_evidence_link_coverage() == 1.0

    def test_full_coverage(self) -> None:
        recipe = MigrationRecipe(
            hunk_plans=[
                PatchHunkPlan(
                    usage_match_ids=["u1"],
                    migration_rule_ids=["r1"],
                    source_claim_ids=["c1"],
                    source_card_ids=["s1"],
                    edit=EditOperation(old_text="old", new_text="new"),
                ),
            ]
        )
        assert recipe.compute_evidence_link_coverage() == 1.0

    def test_partial_coverage(self) -> None:
        recipe = MigrationRecipe(
            hunk_plans=[
                PatchHunkPlan(
                    usage_match_ids=["u1"],
                    migration_rule_ids=["r1"],
                    source_claim_ids=["c1"],
                    source_card_ids=["s1"],
                    edit=EditOperation(old_text="old", new_text="new"),
                ),
                PatchHunkPlan(usage_match_ids=[], migration_rule_ids=["r2"]),
            ]
        )
        assert recipe.compute_evidence_link_coverage() == 0.5

    def test_no_coverage_without_rules(self) -> None:
        recipe = MigrationRecipe(
            hunk_plans=[
                PatchHunkPlan(usage_match_ids=["u1"], migration_rule_ids=[]),
            ]
        )
        assert recipe.compute_evidence_link_coverage() == 0.0

    def test_coverage_ignores_model_value(self) -> None:
        """evidence_link_coverage must be computed, not trusted from model."""
        recipe = MigrationRecipe(
            evidence_link_coverage=0.99,
            hunk_plans=[
                PatchHunkPlan(usage_match_ids=[], migration_rule_ids=[]),
            ]
        )
        # Runtime must call compute_evidence_link_coverage() and ignore 0.99
        assert recipe.compute_evidence_link_coverage() == 0.0


class TestVerificationReport:
    def test_defaults(self) -> None:
        report = VerificationReport()
        assert report.passed is False
        assert len(report.failures) == 0

    def test_with_failures(self) -> None:
        report = VerificationReport(
            passed=False,
            failures=[
                TestFailure(
                    test_name="test_charge",
                    error_message="assert False",
                )
            ],
        )
        assert report.passed is False
        assert len(report.failures) == 1


class TestMigrationDossier:
    def test_defaults(self) -> None:
        dossier = MigrationDossier()
        assert dossier.risk_category == "unproven"
        assert len(dossier.patch_summary) == 0

    def test_with_evidence(self) -> None:
        dossier = MigrationDossier(
            summary="Migrated paymentsdk v1 to v2",
            dependency_change="paymentsdk 1.4.0 -> 2.0.0",
            patch_summary=[
                PatchHunkEvidence(
                    file_path="app/payments.py",
                    hunk_id="hunk_001",
                    source_card_ids=["src_001"],
                    migration_rule_ids=["rule_001"],
                    usage_match_ids=["usage_001"],
                    verification_refs=["vreport_001"],
                )
            ],
            risk_category="proven",
        )
        assert len(dossier.patch_summary) == 1
        assert dossier.risk_category == "proven"


class TestRejectedSource:
    def test_rejected_source(self) -> None:
        rejected = RejectedSource(
            source_card_id="src_999",
            reason="Stale blog post contradicts official guide",
        )
        assert rejected.reason.startswith("Stale")
