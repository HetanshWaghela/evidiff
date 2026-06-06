"""Tool catalog: all 67 ToolSpecs with Tier A/B/C labels.

Tier A: demo-critical tools, fully implemented
Tier B: deterministic fixture-backed tools
Tier C: typed tools returning unsupported_in_demo results
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from evidiff.runtime.registry import (
    AgentState, RiskLevel, SideEffect,
    ToolSpec,
)
from evidiff.tools.dependency import dependency_tools
from evidiff.tools.research import research_tools
from evidiff.tools.repo import repo_tools
from evidiff.tools.symbols import symbols_tools
from evidiff.tools.migration import migration_tools
from evidiff.tools.tests import tests_tools
from evidiff.tools.report import report_tools
from evidiff.tools.eval import eval_tools
from evidiff.tools.subagents import build_subagent_tools
from evidiff.tools.tier_b import tier_b_tools
from evidiff.tools.github import github_tools


# --- Tier C input/output models ---


class UnsupportedInput(BaseModel):
    """Generic input for Tier C tools."""
    pass


class UnsupportedOutput(BaseModel):
    """Generic output for Tier C tools indicating not implemented."""
    status: str = "unsupported_in_demo"
    message: str = "This tool is not implemented in the demo slice."


async def unsupported_impl(args: UnsupportedInput) -> UnsupportedOutput:
    return UnsupportedOutput()


# --- Tier C tool specs ---


def _unsupported_spec(name: str, namespace: str, description: str) -> ToolSpec:
    return ToolSpec(
        name=name,
        namespace=namespace,
        description=description,
        input_model=UnsupportedInput,
        output_model=UnsupportedOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        support_tier="C",
        supported=False,
    ).with_impl(unsupported_impl)


# --- Build full catalog ---


def build_tool_catalog(subagent_manager: Any = None) -> list[ToolSpec]:
    """Build the full tool catalog with 67 tools across 9 namespaces.

    Args:
        subagent_manager: Optional SubagentManager for real subagent tools.
            If None, subagent tools use unsupported stubs.
    """
    tools = []

    # Tier A: from implemented tool modules
    tools.extend(dependency_tools)
    tools.extend(research_tools)
    tools.extend(repo_tools)
    tools.extend(symbols_tools)
    tools.extend(migration_tools)
    tools.extend(tests_tools)
    tools.extend(report_tools)
    tools.extend(eval_tools)
    tools.extend(tier_b_tools)
    tools.extend(github_tools)

    # Subagent tools (real if manager provided, stubs otherwise)
    tools.extend(build_subagent_tools(subagent_manager))

    # Tier B/C: additional tools to reach 67

    # dependency namespace (have 5 implemented, need 9 total)
    tools.extend([
        _unsupported_spec("dependency.update_manifest", "dependency", "Update manifest file"),
    ])

    # research namespace (have 6 implemented, need 10 total)
    tools.extend([
        _unsupported_spec("research.search_web", "research", "Search web for information"),
        _unsupported_spec("research.fetch_url", "research", "Fetch URL content"),
        _unsupported_spec("research.search_github_issues", "research", "Search GitHub issues"),
        _unsupported_spec("research.search_github_code", "research", "Search GitHub code"),
        _unsupported_spec("research.fetch_migration_guide", "research", "Fetch migration guide"),
    ])

    # repo namespace (need 9 total, have 3)
    tools.extend([
    ])

    # symbols namespace (need 7 total, have 3)
    tools.extend([
        _unsupported_spec("symbols.parse_typescript", "symbols", "Parse TypeScript source"),
        _unsupported_spec("symbols.find_definitions", "symbols", "Find symbol definitions"),
        _unsupported_spec("symbols.trace_call_path", "symbols", "Trace call path"),
        _unsupported_spec("symbols.build_usage_graph", "symbols", "Build usage graph"),
    ])

    # migration namespace (need 8 total, have 8)
    # Already complete from migration_tools

    # tests namespace (need 7 total, have 4)
    tools.extend([
        _unsupported_spec("tests.run_command", "tests", "Run arbitrary command"),
        _unsupported_spec("tests.coverage_for_symbols", "tests", "Get coverage for symbols"),
    ])

    # report namespace (have 5 implemented, need 6 total)
    tools.extend([
        _unsupported_spec("report.write_memo", "report", "Write memo"),
    ])

    compositions = {
        "repo.prepare_workspace": ["dependency.read_manifest", "dependency.locate_dependency"],
        "research.extract_source_cards": ["research.rank_sources"],
        "research.rank_sources": ["research.extract_claims"],
        "research.extract_claims": ["migration.extract_rules"],
        "migration.extract_rules": [
            "migration.classify_breaking_changes",
            "migration.build_impact_graph",
            "migration.generate_recipe",
        ],
        "migration.build_impact_graph": ["migration.generate_recipe"],
        "migration.generate_recipe": ["migration.validate_recipe"],
        "migration.validate_recipe": ["migration.apply_recipe"],
        "migration.apply_recipe": [
            "tests.build_verification_report",
            "report.build_evidence_graph",
        ],
        "tests.run_unit_tests": ["tests.build_verification_report"],
        "tests.build_verification_report": [
            "report.build_evidence_graph",
            "migration.review_patch_links",
        ],
        "report.build_evidence_graph": [
            "migration.review_patch_links",
            "report.write_evidence_graph",
            "report.write_pr_dossier",
            "report.write_risk_register",
            "dependency.decision_score",
        ],
        "dependency.check_advisory": ["dependency.decision_score", "report.write_risk_register"],
        "dependency.decision_score": ["report.write_risk_register"],
        "subagents.spawn_migration_reviewer": ["report.write_pr_dossier"],
    }
    promotions = {
        "repo.prepare_workspace": AgentState.DISCOVER_REPO,
        "dependency.read_manifest": AgentState.DISCOVER_REPO,
        "dependency.locate_dependency": AgentState.RESEARCH_UPSTREAM,
        "dependency.check_advisory": AgentState.RESEARCH_UPSTREAM,
        "dependency.decision_score": AgentState.DOSSIER,
        "subagents.spawn_source_researcher": AgentState.RESEARCH_UPSTREAM,
        "research.extract_source_cards": AgentState.RESEARCH_UPSTREAM,
        "research.fetch_release_notes": AgentState.RESEARCH_UPSTREAM,
        "research.fetch_changelog": AgentState.RESEARCH_UPSTREAM,
        "research.rank_sources": AgentState.EXTRACT_RULES,
        "research.extract_claims": AgentState.EXTRACT_RULES,
        "migration.extract_rules": AgentState.EXTRACT_RULES,
        "migration.classify_breaking_changes": AgentState.MAP_IMPACT,
        "repo.search_text": AgentState.MAP_IMPACT,
        "symbols.find_imports": AgentState.MAP_IMPACT,
        "symbols.find_call_sites": AgentState.MAP_IMPACT,
        "migration.build_impact_graph": AgentState.MAP_IMPACT,
        "tests.detect_commands": AgentState.PLAN_RECIPE,
        "migration.generate_recipe": AgentState.PLAN_RECIPE,
        "migration.validate_recipe": AgentState.APPLY_PATCH,
        "migration.apply_recipe": AgentState.VERIFY,
        "tests.select_impacted_tests": AgentState.VERIFY,
        "tests.run_unit_tests": AgentState.VERIFY,
        "tests.build_verification_report": AgentState.VERIFY,
        "tests.analyze_failures": AgentState.REVIEW,
        "repo.git_diff": AgentState.REVIEW,
        "migration.review_patch_links": AgentState.REVIEW,
        "report.build_evidence_graph": AgentState.REVIEW,
        "report.write_risk_register": AgentState.DOSSIER,
        "report.export_trace": AgentState.DONE,
        "subagents.spawn_migration_reviewer": AgentState.DOSSIER,
        "report.write_evidence_graph": AgentState.DOSSIER,
        "report.write_pr_dossier": AgentState.DOSSIER,
    }
    return [
        spec.model_copy(update={
            "composes_with": compositions.get(spec.name, spec.composes_with),
            "promotes_to": promotions.get(spec.name, spec.promotes_to),
        })
        for spec in tools
    ]


# Singleton catalog (no subagent manager, stubs only)
CATALOG = build_tool_catalog()
