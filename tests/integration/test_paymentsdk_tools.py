"""Integration tests: paymentsdk migration tools end-to-end."""

from __future__ import annotations

from pathlib import Path

import pytest

from evidiff.tools.dependency import ReadManifestInput, LocateDependencyInput, read_manifest, locate_dependency
from evidiff.tools.research import (
    ExtractClaimsInput,
    ExtractSourceCardsInput,
    RankSourcesInput,
    extract_claims,
    extract_source_cards,
    rank_sources,
)
from evidiff.tools.repo import SearchTextInput, search_text
from evidiff.tools.symbols import FindImportsInput, FindCallSitesInput, find_imports, find_call_sites
from evidiff.tools.migration import (
    ExtractRulesInput, ClassifyBreakingInput, BuildImpactGraphInput, GenerateRecipeInput, extract_rules, classify_breaking_changes, build_impact_graph,
    generate_recipe, validate_recipe, ValidateRecipeInput, review_patch_links, ReviewPatchLinksInput,
)
from evidiff.tools.tests import DetectCommandsInput, SelectImpactedTestsInput, detect_commands, select_impacted_tests
from evidiff.tools.report import WritePrDossierInput, write_pr_dossier


FIXTURES = Path(__file__).parent.parent / "fixtures"
SHOP_APP = str(FIXTURES / "shop_app")
UPSTREAM = str(FIXTURES / "upstream" / "paymentsdk_v2")


class TestDependencyDiscovery:
    @pytest.mark.asyncio
    async def test_read_manifest_finds_paymentsdk(self):
        result = await read_manifest(ReadManifestInput(repo_root=SHOP_APP))
        assert result.found is True
        dep_names = [d.name for d in result.dependencies]
        assert "paymentsdk" in dep_names

    @pytest.mark.asyncio
    async def test_locate_dependency_finds_usage(self):
        result = await locate_dependency(LocateDependencyInput(
            repo_root=SHOP_APP,
            dep_name="paymentsdk",
        ))
        assert result.found is True
        assert len(result.locations) > 0


class TestSourceExtraction:
    @pytest.mark.asyncio
    async def test_extract_cards_from_corpus(self):
        result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        assert result.total_extracted > 0
        types = [c["source_type"] for c in result.source_cards]
        assert "official_docs" in types

    @pytest.mark.asyncio
    async def test_rank_sources_rejects_stale_blog(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(
            source_cards=cards_result.source_cards,
            authority_threshold=0.75,
        ))
        blog_entries = [r for r in rank_result.rejected if r["source_type"] == "blog"]
        assert len(blog_entries) > 0

    @pytest.mark.asyncio
    async def test_rank_sources_accepts_official_docs(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(
            source_cards=cards_result.source_cards,
            authority_threshold=0.75,
        ))
        official = [r for r in rank_result.accepted if r["source_type"] == "official_docs"]
        assert len(official) > 0


class TestRuleExtraction:
    @pytest.mark.asyncio
    async def test_extract_rules_from_sources(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(source_cards=cards_result.source_cards))
        claims_result = await extract_claims(ExtractClaimsInput(source_cards=rank_result.accepted))
        rules_result = await extract_rules(ExtractRulesInput(
            claims=claims_result.claims,
            dependency_name="paymentsdk",
        ))
        assert rules_result.total_extracted > 0
        old_symbols = [r["old_symbol"] for r in rules_result.rules if r.get("old_symbol")]
        assert any("charge" in s for s in old_symbols)

    @pytest.mark.asyncio
    async def test_classify_breaking_changes(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rules_result = await extract_rules(ExtractRulesInput(
            source_cards=cards_result.source_cards,
            dependency_name="paymentsdk",
        ))
        classify_result = await classify_breaking_changes(ClassifyBreakingInput(rules=rules_result.rules))
        assert classify_result.breaking_count > 0


class TestImpactAnalysis:
    @pytest.mark.asyncio
    async def test_search_finds_old_api(self):
        result = await search_text(SearchTextInput(repo_root=SHOP_APP, pattern="charge"))
        assert result.total_matches > 0

    @pytest.mark.asyncio
    async def test_find_imports_of_paymentsdk(self):
        result = await find_imports(FindImportsInput(repo_root=SHOP_APP, module_name="paymentsdk"))
        assert result.total_found > 0

    @pytest.mark.asyncio
    async def test_find_call_sites_of_charge(self):
        result = await find_call_sites(FindCallSitesInput(repo_root=SHOP_APP, function_name="charge"))
        assert result.total_found > 0

    @pytest.mark.asyncio
    async def test_build_impact_graph(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rules_result = await extract_rules(ExtractRulesInput(
            source_cards=cards_result.source_cards,
            dependency_name="paymentsdk",
        ))
        search_result = await search_text(SearchTextInput(repo_root=SHOP_APP, pattern="paymentsdk"))
        usage_matches = [{
            "rule_id": rules_result.rules[0]["id"],
            "file_path": m.file,
            "line_start": m.line,
            "line_end": m.line,
            "symbol": "paymentsdk",
            "match_kind": "call",
            "confidence": 0.9,
        } for m in search_result.matches]

        impact_result = await build_impact_graph(BuildImpactGraphInput(
            rules=rules_result.rules,
            usage_matches=usage_matches,
            repo_root=SHOP_APP,
        ))
        assert impact_result.node_count > 0
        assert impact_result.edge_count > 0


class TestRecipeAndPatch:
    @pytest.mark.asyncio
    async def test_generate_recipe(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(source_cards=cards_result.source_cards))
        claims_result = await extract_claims(ExtractClaimsInput(source_cards=rank_result.accepted))
        rules_result = await extract_rules(ExtractRulesInput(
            claims=claims_result.claims,
            dependency_name="paymentsdk",
        ))
        search_result = await search_text(SearchTextInput(repo_root=SHOP_APP, pattern="paymentsdk"))
        usage_matches = [{
            "rule_id": rules_result.rules[0]["id"],
            "file_path": m.file,
            "line_start": m.line,
            "line_end": m.line,
            "symbol": "paymentsdk",
            "match_kind": "call",
            "confidence": 0.9,
        } for m in search_result.matches]

        impact_result = await build_impact_graph(BuildImpactGraphInput(
            rules=rules_result.rules,
            usage_matches=usage_matches,
            repo_root=SHOP_APP,
        ))

        recipe_result = await generate_recipe(GenerateRecipeInput(
            rules=rules_result.rules,
            claims=claims_result.claims,
            impact_graph=impact_result.impact_graph,
            repo_root=SHOP_APP,
        ))
        assert recipe_result.hunk_count > 0

    @pytest.mark.asyncio
    async def test_validate_recipe_rejects_incomplete(self):
        recipe = {
            "hunk_plans": [{
                "id": "h1",
                "file_path": "app/payments.py",
                "usage_match_ids": [],
                "migration_rule_ids": ["rule_1"],
                "strategy": "mechanical_replace",
                "rationale": "test",
            }]
        }
        result = await validate_recipe(ValidateRecipeInput(recipe=recipe))
        assert result.valid is False
        assert result.evidence_coverage == 0.0

    @pytest.mark.asyncio
    async def test_review_patch_links(self):
        recipe = {
            "hunk_plans": [{
                "id": "h1",
                "file_path": "app/payments.py",
                "usage_match_ids": ["u1"],
                "migration_rule_ids": ["r1"],
                "strategy": "mechanical_replace",
                "rationale": "test",
            }]
        }
        result = await review_patch_links(ReviewPatchLinksInput(recipe=recipe))
        assert result.complete is False
        assert "Verification did not pass" in result.missing_links


class TestVerification:
    @pytest.mark.asyncio
    async def test_detect_commands(self):
        result = await detect_commands(DetectCommandsInput(repo_root=SHOP_APP))
        # Fixture has pyproject.toml, so pytest config is detected
        assert result.has_pytest is True

    @pytest.mark.asyncio
    async def test_select_impacted_tests(self):
        result = await select_impacted_tests(SelectImpactedTestsInput(
            changed_files=["app/payments.py"],
            repo_root=SHOP_APP,
        ))
        assert len(result.selected_tests) > 0


class TestReport:
    @pytest.mark.asyncio
    async def test_write_dossier_with_evidence_links(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.chdir(tmp_path)
        recipe = {
            "hunk_plans": [{
                "id": "hunk_001",
                "file_path": "app/payments.py",
                "usage_match_ids": ["usage_001"],
                "migration_rule_ids": ["rule_001"],
                "strategy": "mechanical_replace",
                "rationale": "Migrate charge to charges.create",
            }]
        }
        result = await write_pr_dossier(WritePrDossierInput(
            summary="Migrate paymentsdk v1 to v2",
            dependency_change="paymentsdk 1.4.0 -> 2.0.0",
            recipe=recipe,
            verification_report={"passed": True},
            output_path=str(tmp_path / "test_paymentsdk_dossier.md"),
        ))
        assert result.written is True
        assert result.risk_category == "unproven"
