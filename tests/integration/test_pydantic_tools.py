"""Integration tests: pydantic v1->v2 migration pipeline end-to-end (no network)."""

from __future__ import annotations

from pathlib import Path

import pytest

from evidiff.tools.research import (
    ExtractClaimsInput,
    ExtractSourceCardsInput,
    RankSourcesInput,
    extract_claims,
    extract_source_cards,
    rank_sources,
)
from evidiff.tools.migration import (
    BuildImpactGraphInput,
    ClassifyBreakingInput,
    ExtractRulesInput,
    GenerateRecipeInput,
    ValidateRecipeInput,
    build_impact_graph,
    classify_breaking_changes,
    extract_rules,
    generate_recipe,
    validate_recipe,
)
from evidiff.tools.repo import PrepareWorkspaceInput, prepare_workspace


FIXTURES = Path(__file__).parent.parent / "fixtures"
PYDANTIC_APP = str(FIXTURES / "pydantic_v1_app")
UPSTREAM = str(FIXTURES / "upstream" / "pydantic_v2")


class TestPydanticSourceRanking:
    """Corpus ranking: stale_blog rejected, authoritative sources accepted."""

    @pytest.mark.asyncio
    async def test_extract_cards_from_pydantic_corpus(self):
        result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        assert result.total_extracted >= 4
        types = [c["source_type"] for c in result.source_cards]
        assert "official_docs" in types
        assert "blog" in types

    @pytest.mark.asyncio
    async def test_stale_blog_is_rejected(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(
            source_cards=cards_result.source_cards,
            authority_threshold=0.75,
        ))
        blog_entries = [r for r in rank_result.rejected if r["source_type"] == "blog"]
        assert len(blog_entries) > 0, "stale_blog.md must be rejected"
        blog_authority = blog_entries[0]["authority_score"]
        assert blog_authority < 0.75

    @pytest.mark.asyncio
    async def test_official_docs_are_accepted(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(
            source_cards=cards_result.source_cards,
            authority_threshold=0.75,
        ))
        official = [r for r in rank_result.accepted if r["source_type"] == "official_docs"]
        assert len(official) > 0

    @pytest.mark.asyncio
    async def test_release_notes_accepted(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(
            source_cards=cards_result.source_cards,
            authority_threshold=0.75,
        ))
        rn = [r for r in rank_result.accepted if r["source_type"] == "release_notes"]
        assert len(rn) > 0

    @pytest.mark.asyncio
    async def test_changelog_accepted(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(
            source_cards=cards_result.source_cards,
            authority_threshold=0.75,
        ))
        cl = [r for r in rank_result.accepted if r["source_type"] == "changelog"]
        assert len(cl) > 0


class TestPydanticRuleExtraction:
    """Rule extraction correctly identifies pydantic v1->v2 method renames."""

    @pytest.mark.asyncio
    async def test_extract_rules_finds_model_dump_rule(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(source_cards=cards_result.source_cards))
        claims_result = await extract_claims(ExtractClaimsInput(source_cards=rank_result.accepted))
        rules_result = await extract_rules(ExtractRulesInput(
            claims=claims_result.claims,
            dependency_name="pydantic",
        ))
        assert rules_result.total_extracted > 0
        old_symbols = [r["old_symbol"] for r in rules_result.rules if r.get("old_symbol")]
        assert any(".dict(" in s for s in old_symbols), f"Expected .dict( in {old_symbols}"

    @pytest.mark.asyncio
    async def test_extract_rules_finds_parse_obj_rule(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(source_cards=cards_result.source_cards))
        claims_result = await extract_claims(ExtractClaimsInput(source_cards=rank_result.accepted))
        rules_result = await extract_rules(ExtractRulesInput(
            claims=claims_result.claims,
            dependency_name="pydantic",
        ))
        old_symbols = [r["old_symbol"] for r in rules_result.rules if r.get("old_symbol")]
        assert any("parse_obj(" in s for s in old_symbols), f"Expected parse_obj( in {old_symbols}"

    @pytest.mark.asyncio
    async def test_rules_are_classified_as_breaking(self):
        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(source_cards=cards_result.source_cards))
        claims_result = await extract_claims(ExtractClaimsInput(source_cards=rank_result.accepted))
        rules_result = await extract_rules(ExtractRulesInput(
            claims=claims_result.claims,
            dependency_name="pydantic",
        ))
        classify_result = await classify_breaking_changes(ClassifyBreakingInput(rules=rules_result.rules))
        assert classify_result.breaking_count > 0


class TestPydanticPreMigrationTestFailure:
    """Pre-migration: target repo tests fail with pydantic shim (v1 methods absent)."""

    @pytest.mark.asyncio
    async def test_pre_migration_tests_fail(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        """Pre-migration models.py uses .dict() etc. which the strict v2 shim rejects."""
        import subprocess
        import sys

        monkeypatch.chdir(tmp_path)
        workspace_root = tmp_path / "artifacts" / "runs" / "pydantic_pre_test" / "workspace" / "repo"
        result = await prepare_workspace(PrepareWorkspaceInput(
            source_repo=PYDANTIC_APP,
            workspace_root=str(workspace_root),
            dependency_name="pydantic",
        ))
        assert result.prepared

        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=short"],
            cwd=str(workspace_root),
            env={**__import__("os").environ, "PYTHONPATH": ".evidiff_support:."},
            capture_output=True,
            text=True,
            timeout=60,
        )
        # Pre-migration tests MUST fail because pydantic shim has no .dict(), parse_obj() etc.
        assert proc.returncode != 0, (
            "Expected pre-migration tests to FAIL (v1 methods absent in shim), "
            f"but they passed.\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )


class TestPydanticPipelineProducesValidRecipe:
    """Full pipeline: extract sources -> rules -> impact -> recipe -> validate."""

    @pytest.mark.asyncio
    async def test_generate_and_validate_recipe(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.chdir(tmp_path)
        workspace_root = tmp_path / "artifacts" / "runs" / "pydantic_recipe_test" / "workspace" / "repo"

        prep = await prepare_workspace(PrepareWorkspaceInput(
            source_repo=PYDANTIC_APP,
            workspace_root=str(workspace_root),
            dependency_name="pydantic",
        ))
        assert prep.prepared

        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(
            source_cards=cards_result.source_cards,
            authority_threshold=0.75,
        ))
        claims_result = await extract_claims(ExtractClaimsInput(source_cards=rank_result.accepted))
        rules_result = await extract_rules(ExtractRulesInput(
            claims=claims_result.claims,
            dependency_name="pydantic",
        ))
        assert rules_result.total_extracted > 0

        impact_result = await build_impact_graph(BuildImpactGraphInput(
            rules=rules_result.rules,
            repo_root=str(workspace_root),
        ))
        assert impact_result.node_count > 0

        recipe_result = await generate_recipe(GenerateRecipeInput(
            rules=rules_result.rules,
            claims=claims_result.claims,
            impact_graph=impact_result.impact_graph,
            repo_root=str(workspace_root),
            dependency_name="pydantic",
        ))
        assert recipe_result.hunk_count > 0

        validate_result = await validate_recipe(ValidateRecipeInput(
            recipe=recipe_result.recipe,
            rules=rules_result.rules,
            claims=claims_result.claims,
            source_cards=rank_result.accepted,
            impact_graph=impact_result.impact_graph,
        ))
        assert validate_result.valid, f"Recipe invalid: {validate_result.errors}"
        assert validate_result.validation_token != ""
        assert validate_result.evidence_coverage == 1.0


class TestPydanticPostMigrationTestPass:
    """Full pipeline through apply: post-migration tests pass with v2 shim."""

    @pytest.mark.asyncio
    async def test_post_migration_tests_pass(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        import subprocess
        import sys

        monkeypatch.chdir(tmp_path)
        workspace_root = tmp_path / "artifacts" / "runs" / "pydantic_post_test" / "workspace" / "repo"

        prep = await prepare_workspace(PrepareWorkspaceInput(
            source_repo=PYDANTIC_APP,
            workspace_root=str(workspace_root),
            dependency_name="pydantic",
        ))
        assert prep.prepared

        cards_result = await extract_source_cards(ExtractSourceCardsInput(corpus_dir=UPSTREAM))
        rank_result = await rank_sources(RankSourcesInput(
            source_cards=cards_result.source_cards,
            authority_threshold=0.75,
        ))
        claims_result = await extract_claims(ExtractClaimsInput(source_cards=rank_result.accepted))
        rules_result = await extract_rules(ExtractRulesInput(
            claims=claims_result.claims,
            dependency_name="pydantic",
        ))
        impact_result = await build_impact_graph(BuildImpactGraphInput(
            rules=rules_result.rules,
            repo_root=str(workspace_root),
        ))
        recipe_result = await generate_recipe(GenerateRecipeInput(
            rules=rules_result.rules,
            claims=claims_result.claims,
            impact_graph=impact_result.impact_graph,
            repo_root=str(workspace_root),
            dependency_name="pydantic",
        ))
        assert recipe_result.hunk_count > 0

        validate_result = await validate_recipe(ValidateRecipeInput(
            recipe=recipe_result.recipe,
            rules=rules_result.rules,
            claims=claims_result.claims,
            source_cards=rank_result.accepted,
            impact_graph=impact_result.impact_graph,
        ))
        assert validate_result.valid, f"Recipe invalid: {validate_result.errors}"

        from evidiff.tools.migration import apply_recipe, ApplyRecipeInput
        apply_result = await apply_recipe(ApplyRecipeInput(
            recipe=recipe_result.recipe,
            repo_root=str(workspace_root),
            validation_token=validate_result.validation_token,
        ))
        assert apply_result.applied, f"Apply failed: {apply_result.error}"
        assert apply_result.hunks_applied > 0

        # Post-migration: tests must PASS with v2 shim
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=short"],
            cwd=str(workspace_root),
            env={**__import__("os").environ, "PYTHONPATH": ".evidiff_support:."},
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, (
            "Expected post-migration tests to PASS, but they failed.\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )


class TestPydanticFakeScriptedRun:
    """Full scripted pipeline reaches proven/completed state (no network)."""

    @pytest.mark.asyncio
    async def test_scripted_pydantic_run_completes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from evidiff.runtime.agent import AgentRuntime, RunBudget
        from evidiff.runtime.context import ContextManager
        from evidiff.runtime.events import EventType
        from evidiff.runtime.executor import Executor, ExecutorConfig
        from evidiff.runtime.model_client import FakeModelClient
        from evidiff.runtime.policy import PolicyConfig
        from evidiff.runtime.registry import ToolRegistry
        from evidiff.runtime.subagents import SubagentManager
        from evidiff.demo.scripted_runs import pydantic_v2_migration_script, subagent_child_script
        from evidiff.tools.catalog import build_tool_catalog

        # Resolve fixture paths as absolute before changing CWD.
        pydantic_app = str(FIXTURES / "pydantic_v1_app")
        upstream = str(FIXTURES / "upstream" / "pydantic_v2")

        # Chdir to tmp_path so prepare_workspace's artifact_runs check passes.
        monkeypatch.chdir(tmp_path)
        artifact_root = tmp_path / "artifacts" / "runs" / "pydantic_scripted_test"
        artifact_root.mkdir(parents=True)

        decisions = pydantic_v2_migration_script(
            source_repo=pydantic_app,
            corpus_dir=upstream,
            artifact_root=str(artifact_root),
        )

        model_client = FakeModelClient(decisions)
        subagent_manager = SubagentManager(
            model_client=model_client,
            parent_run_id="pydantic_test_parent",
            artifact_root=artifact_root,
            child_decision_factory=subagent_child_script,
        )

        registry = ToolRegistry()
        for spec in build_tool_catalog(subagent_manager=subagent_manager):
            registry.register(spec)

        # Policy: read from fixtures (absolute), write to artifact_root.
        policy = PolicyConfig(
            repo_root=str(FIXTURES),
            artifact_root=str(artifact_root),
            allow_network=False,
        )
        executor = Executor(registry, ExecutorConfig(policy=policy))

        budget = RunBudget(max_steps=80, remaining_steps=80)
        runtime = AgentRuntime(
            model_client=model_client,
            registry=registry,
            goal="Migrate pydantic v1 -> v2 method names",
            budget=budget,
            executor=executor,
            context_manager=ContextManager(artifact_root),
        )

        state = await runtime.run()

        errors = [e for e in runtime.events if e.event_type == EventType.TOOL_ERROR]
        assert not errors, f"Tool errors: {[(e.tool_name, e.error_message) for e in errors]}"
        assert state.terminal_result is not None
        assert state.terminal_result.status == "completed"

        # Verify dossier was written
        dossier = artifact_root / "migration_dossier.md"
        assert dossier.exists(), "migration_dossier.md must be produced"
