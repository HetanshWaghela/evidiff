"""End-to-end proof that the paymentsdk demo is a real evidence-locked migration."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from evidiff.tools.migration import (
    ApplyRecipeInput,
    BuildImpactGraphInput,
    ExtractRulesInput,
    GenerateRecipeInput,
    ReviewPatchLinksInput,
    ValidateRecipeInput,
    apply_recipe,
    build_impact_graph,
    extract_rules,
    generate_recipe,
    review_patch_links,
    validate_recipe,
)
from evidiff.tools.repo import PrepareWorkspaceInput, prepare_workspace
from evidiff.tools.report import (
    BuildEvidenceGraphInput,
    WritePrDossierInput,
    build_evidence_graph,
    write_pr_dossier,
)
from evidiff.tools.research import (
    ExtractClaimsInput,
    ExtractSourceCardsInput,
    RankSourcesInput,
    extract_claims,
    extract_source_cards,
    rank_sources,
)
from evidiff.tools.tests import (
    BuildVerificationReportInput,
    RunCommandInput,
    build_verification_report,
    run_unit_tests,
)


ROOT = Path(__file__).parents[2]
SHOP_APP = ROOT / "tests" / "fixtures" / "shop_app"
UPSTREAM = ROOT / "tests" / "fixtures" / "upstream" / "paymentsdk_v2"


@pytest.mark.asyncio
async def test_real_patch_has_full_evidence_path_and_proven_dossier(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = (SHOP_APP / "app" / "payments.py").read_text()
    monkeypatch.chdir(tmp_path)
    workspace_result = await prepare_workspace(PrepareWorkspaceInput(
        source_repo=str(SHOP_APP),
        workspace_root="artifacts/runs/test_vertical/workspace/repo",
    ))
    workspace = Path(workspace_result.workspace_root)

    cards = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=str(UPSTREAM)))
    ranked = await rank_sources(RankSourcesInput(source_cards=cards.source_cards))
    claims = await extract_claims(ExtractClaimsInput(source_cards=ranked.accepted))
    rules = await extract_rules(ExtractRulesInput(
        claims=claims.claims,
        dependency_name="paymentsdk",
    ))
    impact = await build_impact_graph(BuildImpactGraphInput(
        rules=rules.rules,
        repo_root=str(workspace),
    ))
    recipe = await generate_recipe(GenerateRecipeInput(
        rules=rules.rules,
        claims=claims.claims,
        impact_graph=impact.impact_graph,
        repo_root=str(workspace),
    ))
    validation = await validate_recipe(ValidateRecipeInput(
        recipe=recipe.recipe,
        rules=rules.rules,
        claims=claims.claims,
        source_cards=ranked.accepted,
        impact_graph=impact.impact_graph,
    ))
    assert validation.valid is True

    patch = await apply_recipe(ApplyRecipeInput(
        recipe=recipe.recipe,
        repo_root=str(workspace),
        validation_token=validation.validation_token,
    ))
    assert patch.applied is True
    assert patch.files_changed == ["app/payments.py", "tests/test_payments.py"]
    assert patch.unified_diff
    assert (SHOP_APP / "app" / "payments.py").read_text() == original

    command = await run_unit_tests(RunCommandInput(
        command=f"{sys.executable} -m pytest -q",
        environment={"PYTHONPATH": ".evidiff_support:."},
        repo_root=str(workspace),
    ))
    assert command.passed is True
    verification = await build_verification_report(BuildVerificationReportInput(
        command_result=command.model_dump(),
        applied_hunks=patch.applied_hunks,
    ))
    graph = await build_evidence_graph(BuildEvidenceGraphInput(
        source_cards=ranked.accepted,
        claims=claims.claims,
        rules=rules.rules,
        impact_graph=impact.impact_graph,
        recipe=recipe.recipe,
        applied_hunks=patch.applied_hunks,
        verification_report=verification.verification_report,
    ))
    assert graph.complete is True
    assert graph.coverage == 1.0
    assert all(graph.evidence_paths.values())

    review = await review_patch_links(ReviewPatchLinksInput(
        recipe=recipe.recipe,
        applied_hunks=patch.applied_hunks,
        evidence_graph=graph.evidence_graph,
        verification_report=verification.verification_report,
    ))
    assert review.complete is True
    assert review.verdict["recommendation"] == "accept"

    dossier = await write_pr_dossier(WritePrDossierInput(
        summary="Evidence-locked paymentsdk migration",
        dependency_change="paymentsdk 1.4.0 -> 2.0.0",
        accepted_sources=ranked.accepted,
        rejected_sources=ranked.rejected,
        claims=claims.claims,
        migration_rules=rules.rules,
        impact_graph=impact.impact_graph,
        recipe=recipe.recipe,
        applied_hunks=patch.applied_hunks,
        evidence_graph=graph.evidence_graph,
        verification_report=verification.verification_report,
        review_verdict=review.verdict,
        output_path="artifacts/runs/test_vertical/migration_dossier.md",
    ))
    assert dossier.risk_category == "unproven"
    assert "Independent child reviewer result artifact is missing" in dossier.dossier[
        "unresolved_risks"
    ]
    assert all(item["evidence_path"] for item in dossier.dossier["patch_summary"])
    assert any(source["source_type"] == "blog" for source in ranked.rejected)
    rejected_ids = {source["id"] for source in ranked.rejected}
    assert not rejected_ids.intersection({claim["source_card_id"] for claim in claims.claims})


@pytest.mark.asyncio
async def test_apply_recipe_refuses_to_mutate_source_fixture() -> None:
    result = await apply_recipe(ApplyRecipeInput(recipe={"hunk_plans": []}, repo_root=str(SHOP_APP)))
    assert result.applied is False
    assert "isolated" in result.error


@pytest.mark.asyncio
async def test_apply_recipe_refuses_artifact_sibling_prefix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    sibling = tmp_path / "artifacts" / "runs-escape"
    sibling.mkdir(parents=True)
    result = await apply_recipe(ApplyRecipeInput(recipe={"hunk_plans": []}, repo_root=str(sibling)))
    assert result.applied is False
    assert "isolated" in result.error


@pytest.mark.asyncio
async def test_apply_recipe_rejects_public_recipe_hash_as_validation_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    workspace = tmp_path / "artifacts" / "runs" / "forged" / "workspace" / "repo"
    workspace.mkdir(parents=True)
    recipe = {"hunk_plans": []}
    public_hash = hashlib.sha256(
        json.dumps(recipe, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    result = await apply_recipe(ApplyRecipeInput(
        recipe=recipe,
        repo_root=str(workspace),
        validation_token=public_hash,
    ))
    assert result.applied is False
    assert "matching validation token" in result.error


@pytest.mark.asyncio
async def test_recipe_validation_rejects_fabricated_evidence_ids() -> None:
    result = await validate_recipe(ValidateRecipeInput(
        recipe={"hunk_plans": [{
            "file_path": "app/payments.py",
            "usage_match_ids": ["fake_usage"],
            "migration_rule_ids": ["fake_rule"],
            "source_claim_ids": ["fake_claim"],
            "source_card_ids": ["fake_source"],
            "edit": {"old_text": "old", "new_text": "new"},
        }]},
    ))
    assert result.valid is False
    assert result.validation_token == ""


@pytest.mark.asyncio
async def test_failed_verification_cannot_produce_proven_dossier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    dossier = await write_pr_dossier(WritePrDossierInput(
        summary="failed proof",
        applied_hunks=[{
            "id": "applied_1",
            "plan_id": "plan_1",
            "file_path": "app/payments.py",
        }],
        verification_report={
            "passed": True,
            "results": [{
                "id": "verify_1",
                "command": "python -m pytest",
                "exit_code": 1,
                "passed": False,
                "affected_hunk_ids": ["applied_1"],
            }],
        },
        review_verdict={
            "accepted_hunk_ids": ["applied_1"],
            "recommendation": "accept",
        },
        output_path=str(tmp_path / "dossier.md"),
    ))
    assert dossier.risk_category == "unproven"
