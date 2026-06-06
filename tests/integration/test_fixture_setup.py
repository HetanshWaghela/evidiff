"""Integration tests: fixture setup and composition validation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest


@pytest.fixture
def shop_app_root() -> Path:
    return Path(__file__).parent.parent / "fixtures" / "shop_app"


@pytest.fixture
def upstream_root() -> Path:
    return Path(__file__).parent.parent / "fixtures" / "upstream" / "paymentsdk_v2"


class TestShopAppFixture:
    def test_payments_module_exists(self, shop_app_root: Path) -> None:
        payments = shop_app_root / "app" / "payments.py"
        assert payments.exists()

    def test_payments_has_old_api(self, shop_app_root: Path) -> None:
        content = (shop_app_root / "app" / "payments.py").read_text()
        assert "paymentsdk" in content
        assert "charge" in content
        assert "refund" in content

    def test_payments_has_old_signatures(self, shop_app_root: Path) -> None:
        content = (shop_app_root / "app" / "payments.py").read_text()
        assert "token" in content
        assert "idempotency_key" in content
        assert "charge_id" in content

    def test_test_file_exists(self, shop_app_root: Path) -> None:
        test_file = shop_app_root / "tests" / "test_payments.py"
        assert test_file.exists()

    def test_test_file_has_old_api_tests(self, shop_app_root: Path) -> None:
        content = (shop_app_root / "tests" / "test_payments.py").read_text()
        assert "process_payment" in content
        assert "process_refund" in content
        assert "charge" in content
        assert "refund" in content

    def test_requirements_txt(self, shop_app_root: Path) -> None:
        req = (shop_app_root / "requirements.txt").read_text()
        assert "paymentsdk" in req


class TestUpstreamFixture:
    def test_migration_guide_exists(self, upstream_root: Path) -> None:
        guide = upstream_root / "migration_guide.md"
        assert guide.exists()

    def test_release_notes_exists(self, upstream_root: Path) -> None:
        notes = upstream_root / "release_notes.md"
        assert notes.exists()

    def test_changelog_exists(self, upstream_root: Path) -> None:
        changelog = upstream_root / "changelog.md"
        assert changelog.exists()

    def test_advisory_exists(self, upstream_root: Path) -> None:
        advisory = upstream_root / "advisory.json"
        assert advisory.exists()

    def test_stale_blog_exists(self, upstream_root: Path) -> None:
        blog = upstream_root / "stale_blog.md"
        assert blog.exists()

    def test_migration_guide_mentions_charge(self, upstream_root: Path) -> None:
        content = (upstream_root / "migration_guide.md").read_text()
        assert "charge" in content.lower()
        assert "PaymentClient" in content

    def test_migration_guide_mentions_refund(self, upstream_root: Path) -> None:
        content = (upstream_root / "migration_guide.md").read_text()
        assert "refund" in content.lower()
        assert "payment_method_id" in content

    def test_advisory_is_valid_json(self, upstream_root: Path) -> None:
        advisory = json.loads((upstream_root / "advisory.json").read_text())
        assert "severity" in advisory
        assert "fixed_in" in advisory

    def test_stale_blog_recommends_v1(self, upstream_root: Path) -> None:
        """The stale blog should contradict the official guide."""
        content = (upstream_root / "stale_blog.md").read_text()
        assert "v1" in content.lower() or "1.x" in content


class TestModelValidation:
    def test_source_card_from_fixture_data(self) -> None:
        from evidiff.models.evidence import SourceCard
        card = SourceCard(
            url="fixture://paymentsdk_v2/migration_guide.md",
            title="paymentsdk v2 Migration Guide",
            source_type="official_docs",
            authority_score=0.95,
            claims=["charge() renamed to charges.create()"],
        )
        assert card.authority_score == 0.95
        assert len(card.claims) == 1

    def test_migration_rule_from_fixture_data(self) -> None:
        from evidiff.models.rules import MigrationRule
        rule = MigrationRule(
            kind="renamed_api",
            old_symbol="paymentsdk.charge",
            new_symbol="PaymentClient.charges.create",
            source_claim_ids=["claim_001"],
            confidence=0.9,
        )
        assert rule.old_symbol == "paymentsdk.charge"
        assert rule.new_symbol == "PaymentClient.charges.create"

    def test_usage_match_from_fixture_data(self) -> None:
        from evidiff.models.impact import UsageMatch
        match = UsageMatch(
            rule_id="rule_001",
            file_path="app/payments.py",
            line_start=5,
            line_end=8,
            symbol="paymentsdk.charge",
            match_kind="call",
            confidence=0.95,
        )
        assert match.file_path == "app/payments.py"
        assert match.symbol == "paymentsdk.charge"

    def test_recipe_evidence_coverage_computed(self) -> None:
        from evidiff.models.migration import EditOperation, MigrationRecipe, PatchHunkPlan
        recipe = MigrationRecipe(
            evidence_link_coverage=0.99,
            hunk_plans=[
                PatchHunkPlan(
                    usage_match_ids=["u1"],
                    migration_rule_ids=["r1"],
                    source_claim_ids=["c1"],
                    source_card_ids=["s1"],
                    edit=EditOperation(old_text="old", new_text="new"),
                ),
                PatchHunkPlan(usage_match_ids=[], migration_rule_ids=[]),
            ]
        )
        computed = recipe.compute_evidence_link_coverage()
        assert computed == 0.5
        assert recipe.evidence_link_coverage == 0.99  # model value unchanged

    def test_dossier_links_all_evidence(self) -> None:
        from evidiff.models.dossier import MigrationDossier, PatchHunkEvidence
        dossier = MigrationDossier(
            summary="Test migration",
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
        )
        assert len(dossier.patch_summary) == 1
        assert len(dossier.patch_summary[0].source_card_ids) == 1
        assert len(dossier.patch_summary[0].verification_refs) == 1
