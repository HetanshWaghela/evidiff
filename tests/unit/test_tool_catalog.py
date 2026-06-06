"""Tests for tool catalog: 50+ tools, 4+ namespaces, Tier C returns unsupported."""

from __future__ import annotations

import pytest

from evidiff.tools.catalog import build_tool_catalog
from evidiff.runtime.registry import ToolRegistry
from evidiff.tools.catalog import UnsupportedOutput


class TestToolCatalog:
    def test_catalog_has_50_plus_tools(self) -> None:
        catalog = build_tool_catalog()
        assert len(catalog) >= 50

    def test_catalog_has_4_plus_namespaces(self) -> None:
        catalog = build_tool_catalog()
        namespaces = set(t.namespace for t in catalog)
        assert len(namespaces) >= 4

    def test_all_namespaces_present(self) -> None:
        catalog = build_tool_catalog()
        namespaces = set(t.namespace for t in catalog)
        expected = {"dependency", "research", "repo", "symbols", "migration", "tests", "report", "eval", "subagents"}
        assert expected.issubset(namespaces)

    def test_no_duplicate_tool_names(self) -> None:
        catalog = build_tool_catalog()
        names = [t.name for t in catalog]
        assert len(names) == len(set(names))

    def test_catalog_loads_into_registry(self) -> None:
        catalog = build_tool_catalog()
        reg = ToolRegistry()
        for spec in catalog:
            reg.register(spec)
        assert reg.tool_count() >= 50
        assert reg.namespace_count() >= 4

    def test_tier_a_tools_have_implementations(self) -> None:
        tier_a_names = [
            "dependency.read_manifest", "dependency.read_lockfile", "dependency.locate_dependency",
            "research.extract_source_cards", "research.rank_sources",
            "migration.extract_rules", "migration.classify_breaking_changes",
            "migration.build_impact_graph", "migration.generate_recipe",
            "migration.validate_recipe", "migration.apply_recipe",
            "migration.apply_patch", "migration.review_patch_links",
            "repo.search_text", "repo.read_files", "repo.git_diff",
            "symbols.parse_python", "symbols.find_imports", "symbols.find_call_sites",
            "tests.detect_commands", "tests.select_impacted_tests",
            "tests.run_unit_tests", "tests.analyze_failures",
            "report.write_evidence_graph", "report.write_pr_dossier",
        ]
        catalog = build_tool_catalog()
        catalog_map = {t.name: t for t in catalog}
        for name in tier_a_names:
            spec = catalog_map.get(name)
            assert spec is not None, f"Missing tier A tool: {name}"
            assert spec._impl is not None, f"Tier A tool {name} has no implementation"

    def test_tier_c_tools_return_unsupported(self) -> None:
        tier_c_names = [
            "research.search_web",
            "symbols.parse_typescript", "eval.load_cases", "subagents.spawn_source_researcher",
        ]
        catalog = build_tool_catalog()
        catalog_map = {t.name: t for t in catalog}
        for name in tier_c_names:
            spec = catalog_map.get(name)
            assert spec is not None, f"Missing tier C tool: {name}"
            assert spec._impl is not None, f"Tier C tool {name} has no implementation"

    @pytest.mark.asyncio
    async def test_tier_c_tools_return_unsupported_output(self) -> None:
        catalog = build_tool_catalog()
        catalog_map = {t.name: t for t in catalog}
        spec = catalog_map["research.search_web"]
        result = await spec._impl(spec.input_model())
        assert isinstance(result, UnsupportedOutput)
        assert result.status == "unsupported_in_demo"

    def test_tool_schemas_validate(self) -> None:
        """All tool input/output models should be valid Pydantic models."""
        catalog = build_tool_catalog()
        for spec in catalog:
            # Input model should have a schema
            schema = spec.input_model.model_json_schema()
            assert "type" in schema or "$defs" in schema
            # Output model should have a schema
            schema = spec.output_model.model_json_schema()
            assert "type" in schema or "$defs" in schema

    def test_tool_spec_fields_complete(self) -> None:
        """All tool specs should have required fields."""
        catalog = build_tool_catalog()
        for spec in catalog:
            assert spec.name
            assert spec.namespace
            assert spec.version
            assert spec.description
            assert spec.input_model is not None
            assert spec.output_model is not None

    def test_catalog_declares_capability_tiers_and_composition(self) -> None:
        catalog = build_tool_catalog()
        by_name = {spec.name: spec for spec in catalog}
        assert sum(spec.supported for spec in catalog) >= 50
        assert all(not spec.visible_in_states for spec in catalog if not spec.supported)
        assert "migration.validate_recipe" in by_name["migration.generate_recipe"].composes_with
        assert "report.write_pr_dossier" in by_name[
            "subagents.spawn_migration_reviewer"
        ].composes_with
        assert by_name["migration.validate_recipe"].promotes_to.value == "apply_patch"

    def test_migration_namespace_complete(self) -> None:
        """Migration namespace should have all 8 tools."""
        catalog = build_tool_catalog()
        migration_tools = [t for t in catalog if t.namespace == "migration"]
        assert len(migration_tools) == 8

    def test_eval_namespace_complete(self) -> None:
        """Eval namespace should have all 7 tools."""
        catalog = build_tool_catalog()
        eval_tools = [t for t in catalog if t.namespace == "eval"]
        assert len(eval_tools) == 7
