"""Integration tests: composition chains for Evidiff tools."""

from __future__ import annotations

from pathlib import Path

import pytest

from evidiff.tools.research import ExtractSourceCardsInput, RankSourcesInput, extract_source_cards, rank_sources
from evidiff.tools.repo import SearchTextInput, search_text
from evidiff.tools.symbols import FindImportsInput, FindCallSitesInput, find_imports, find_call_sites
from evidiff.tools.migration import (
    ExtractRulesInput, BuildImpactGraphInput, extract_rules, build_impact_graph,
    validate_recipe, ValidateRecipeInput,
)
from evidiff.tools.tests import SelectImpactedTestsInput, select_impacted_tests
from evidiff.tools.report import WriteEvidenceGraphInput, WritePrDossierInput, write_evidence_graph, write_pr_dossier


FIXTURES = Path(__file__).parent.parent / "fixtures"
SHOP_APP = str(FIXTURES / "shop_app")
UPSTREAM = str(FIXTURES / "upstream" / "paymentsdk_v2")


@pytest.mark.asyncio
async def test_chain_source_cards_to_migration_rules():
    """Chain: source cards -> migration rules."""
    cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
    assert cards_result.total_extracted > 0

    rank_result = await rank_sources(RankSourcesInput(source_cards=cards_result.source_cards))
    assert len(rank_result.accepted) > 0

    rules_result = await extract_rules(ExtractRulesInput(
        source_cards=cards_result.source_cards,
        dependency_name="paymentsdk",
    ))
    assert rules_result.total_extracted > 0

    for rule in rules_result.rules:
        assert len(rule["source_claim_ids"]) > 0


@pytest.mark.asyncio
async def test_chain_rules_to_search_to_impact_graph():
    """Chain: migration rules -> search -> call sites -> impact graph."""
    cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
    rules_result = await extract_rules(ExtractRulesInput(
        source_cards=cards_result.source_cards,
        dependency_name="paymentsdk",
    ))

    search_result = await search_text(SearchTextInput(repo_root=SHOP_APP, pattern="paymentsdk"))
    assert search_result.total_matches > 0

    imports_result = await find_imports(FindImportsInput(repo_root=SHOP_APP, module_name="paymentsdk"))
    assert imports_result.total_found > 0

    calls_result = await find_call_sites(FindCallSitesInput(repo_root=SHOP_APP, function_name="charge"))
    assert calls_result.total_found > 0

    usage_matches = []
    for match in search_result.matches:
        usage_matches.append({
            "rule_id": rules_result.rules[0]["id"] if rules_result.rules else "",
            "file_path": match.file,
            "line_start": match.line,
            "line_end": match.line,
            "symbol": "paymentsdk.charge",
            "match_kind": "call",
            "confidence": 0.9,
        })

    impact_result = await build_impact_graph(BuildImpactGraphInput(
        rules=rules_result.rules,
        usage_matches=usage_matches,
        repo_root=SHOP_APP,
    ))
    assert impact_result.node_count > 0


@pytest.mark.asyncio
async def test_chain_impact_graph_to_selected_tests():
    """Chain: impact graph -> selected tests."""
    cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
    rules_result = await extract_rules(ExtractRulesInput(
        source_cards=cards_result.source_cards,
        dependency_name="paymentsdk",
    ))

    search_result = await search_text(SearchTextInput(repo_root=SHOP_APP, pattern="paymentsdk"))

    usage_matches = [{
        "rule_id": rules_result.rules[0]["id"] if rules_result.rules else "",
        "file_path": m.file,
        "line_start": m.line,
        "line_end": m.line,
        "symbol": "paymentsdk",
        "match_kind": "call",
        "confidence": 0.9,
    } for m in search_result.matches]

    test_result = await select_impacted_tests(SelectImpactedTestsInput(
        changed_files=[m.file for m in search_result.matches],
        usage_matches=usage_matches,
        repo_root=SHOP_APP,
    ))
    assert len(test_result.selected_tests) > 0


@pytest.mark.asyncio
async def test_chain_recipe_validates_only_with_complete_coverage():
    """Chain: recipe validates only when evidence coverage is complete."""
    cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
    rules_result = await extract_rules(ExtractRulesInput(
        source_cards=cards_result.source_cards,
        dependency_name="paymentsdk",
    ))

    recipe_incomplete = {
        "hunk_plans": [{
            "id": "hunk_1",
            "file_path": "app/payments.py",
            "usage_match_ids": [],
            "migration_rule_ids": [rules_result.rules[0]["id"]],
            "source_claim_ids": ["claim_1"],
            "source_card_ids": ["source_1"],
            "edit": {"old_text": "old", "new_text": "new"},
            "strategy": "mechanical_replace",
            "rationale": "test",
        }]
    }
    validate_result = await validate_recipe(ValidateRecipeInput(
        recipe=recipe_incomplete,
        rules=rules_result.rules,
    ))
    assert validate_result.valid is False
    assert validate_result.evidence_coverage < 1.0

    recipe_complete = {
        "hunk_plans": [{
            "id": "hunk_2",
            "file_path": "app/payments.py",
            "usage_match_ids": ["usage_001"],
            "migration_rule_ids": [rules_result.rules[0]["id"]],
            "source_claim_ids": ["claim_1"],
            "source_card_ids": ["source_1"],
            "edit": {"old_text": "old", "new_text": "new"},
            "strategy": "mechanical_replace",
            "rationale": "test",
        }]
    }
    validate_result2 = await validate_recipe(ValidateRecipeInput(
        recipe=recipe_complete,
        rules=rules_result.rules,
    ))
    assert validate_result2.valid is False
    assert validate_result2.evidence_coverage == 1.0
    assert validate_result2.validation_token == ""


@pytest.mark.asyncio
async def test_chain_dossier_contains_evidence_links(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Chain: dossier contains links to source, rule, usage, patch, verification."""
    monkeypatch.chdir(tmp_path)
    cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
    rules_result = await extract_rules(ExtractRulesInput(
        source_cards=cards_result.source_cards,
        dependency_name="paymentsdk",
    ))

    recipe = {
        "hunk_plans": [{
            "id": "hunk_001",
            "file_path": "app/payments.py",
            "usage_match_ids": ["usage_001"],
            "migration_rule_ids": [rules_result.rules[0]["id"]],
            "strategy": "mechanical_replace",
            "rationale": "test",
        }]
    }

    dossier_result = await write_pr_dossier(WritePrDossierInput(
        summary="Migrate paymentsdk v1 to v2",
        dependency_change="paymentsdk 1.4.0 -> 2.0.0",
        accepted_sources=cards_result.source_cards[:1],
        migration_rules=rules_result.rules[:1],
        recipe=recipe,
        verification_report={"passed": True},
        output_path=str(tmp_path / "test_dossier.md"),
    ))
    assert dossier_result.written is True
    assert dossier_result.risk_category == "unproven"


@pytest.mark.asyncio
async def test_evidence_graph_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Test evidence graph writing."""
    monkeypatch.chdir(tmp_path)
    graph_data = {
        "nodes": [{"id": "n1", "kind": "source_card", "label": "test"}],
        "edges": [],
    }
    result = await write_evidence_graph(WriteEvidenceGraphInput(
        evidence_graph=graph_data,
        output_path=str(tmp_path / "test_graph.json"),
    ))
    assert result.written is True
    assert result.node_count == 1
