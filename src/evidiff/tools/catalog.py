"""Tool catalog: all 67 ToolSpecs with Tier A/B/C labels.

Tier A: demo-critical tools, fully implemented
Tier B: deterministic fixture-backed tools
Tier C: typed tools returning unsupported_in_demo results
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from evidiff.runtime.registry import (
    RiskLevel, SideEffect,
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

    # Subagent tools (real if manager provided, stubs otherwise)
    tools.extend(build_subagent_tools(subagent_manager))

    # Tier B/C: additional tools to reach 67

    # dependency namespace (need 9 total, have 3)
    tools.extend([
        _unsupported_spec("dependency.detect_managers", "dependency", "Detect package managers in repo"),
        _unsupported_spec("dependency.list_dependencies", "dependency", "List all dependencies"),
        _unsupported_spec("dependency.compare_versions", "dependency", "Compare dependency versions"),
        _unsupported_spec("dependency.check_advisory", "dependency", "Check security advisories"),
        _unsupported_spec("dependency.update_manifest", "dependency", "Update manifest file"),
        _unsupported_spec("dependency.decision_score", "dependency", "Score dependency decision"),
    ])

    # research namespace (need 10 total, have 2)
    tools.extend([
        _unsupported_spec("research.search_web", "research", "Search web for information"),
        _unsupported_spec("research.fetch_url", "research", "Fetch URL content"),
        _unsupported_spec("research.search_github_issues", "research", "Search GitHub issues"),
        _unsupported_spec("research.search_github_code", "research", "Search GitHub code"),
        _unsupported_spec("research.fetch_release_notes", "research", "Fetch release notes"),
        _unsupported_spec("research.fetch_changelog", "research", "Fetch changelog"),
        _unsupported_spec("research.fetch_migration_guide", "research", "Fetch migration guide"),
        _unsupported_spec("research.dedupe_sources", "research", "Deduplicate sources"),
    ])

    # repo namespace (need 9 total, have 3)
    tools.extend([
        _unsupported_spec("repo.build_tree", "repo", "Build repository file tree"),
        _unsupported_spec("repo.detect_stack", "repo", "Detect tech stack"),
        _unsupported_spec("repo.read_file", "repo", "Read single file"),
        _unsupported_spec("repo.find_configs", "repo", "Find configuration files"),
        _unsupported_spec("repo.find_entrypoints", "repo", "Find entry points"),
        _unsupported_spec("repo.git_status", "repo", "Get git status"),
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
        _unsupported_spec("tests.read_report", "tests", "Read test report"),
    ])

    # report namespace (need 6 total, have 2)
    tools.extend([
        _unsupported_spec("report.write_risk_register", "report", "Write risk register"),
        _unsupported_spec("report.write_memo", "report", "Write memo"),
        _unsupported_spec("report.export_trace", "report", "Export trace"),
        _unsupported_spec("report.read_evidence_graph", "report", "Read evidence graph"),
    ])

    return tools


# Singleton catalog (no subagent manager, stubs only)
CATALOG = build_tool_catalog()
