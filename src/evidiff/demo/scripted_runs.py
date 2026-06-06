"""Deterministic model decisions for the evidence-locked paymentsdk and pydantic demos."""

from __future__ import annotations

import sys

from evidiff.runtime.model_client import AgentDecision, FinalResult


WORKSPACE = "artifacts/runs/demo_paymentsdk/workspace/repo"
PYDANTIC_WORKSPACE = "artifacts/runs/demo_pydantic/workspace/repo"


def ref(tool: str, path: str) -> dict[str, str]:
    return {"$from_tool": tool, "path": f"output.{path}" if path else "output"}


def subagent_child_script(
    agent_name: str,
    task: str,
    *,
    corpus_dir: str = "tests/fixtures/upstream/paymentsdk_v2",
    workspace: str = WORKSPACE,
) -> list[AgentDecision]:
    """Deterministic but isolated child-agent trajectories."""
    if agent_name == "source_researcher":
        return [
            AgentDecision(
                tool_name="research.extract_source_cards",
                arguments={"corpus_dir": corpus_dir},
            ),
            AgentDecision(
                tool_name="research.rank_sources",
                arguments={
                    "source_cards": ref("research.extract_source_cards", "source_cards"),
                    "authority_threshold": 0.75,
                },
            ),
            AgentDecision(final=FinalResult(summary=f"{task}: authoritative sources ranked")),
        ]
    if agent_name == "migration_reviewer":
        return [
            AgentDecision(tool_name="migration.review_patch_links", arguments={
                "recipe": ref("subagents.review_input", "recipe"),
                "evidence_graph": ref("subagents.review_input", "evidence_graph"),
                "applied_hunks": ref("subagents.review_input", "applied_hunks"),
                "verification_report": ref("subagents.review_input", "verification_report"),
            }),
            AgentDecision(final=FinalResult(summary=f"{task}: isolated reviewer inspected workspace")),
        ]
    return [AgentDecision(final=FinalResult(summary=f"{task}: no child script configured"))]


def paymentsdk_v2_migration_script(
    *,
    source_repo: str = "tests/fixtures/shop_app",
    corpus_dir: str = "tests/fixtures/upstream/paymentsdk_v2",
    artifact_root: str = "artifacts/runs/demo_paymentsdk",
    test_command: str | None = None,
) -> list[AgentDecision]:
    """A 25-call trajectory where every critical output composes into the next."""
    workspace = f"{artifact_root.rstrip('/')}/workspace/repo"
    test_command = test_command or f"{sys.executable} -m pytest -q"
    return [
        AgentDecision(tool_name="repo.prepare_workspace", arguments={
            "source_repo": source_repo,
            "workspace_root": workspace,
        }),
        AgentDecision(tool_name="dependency.read_manifest", arguments={
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
            "manifest_name": "requirements.txt",
        }),
        AgentDecision(tool_name="dependency.locate_dependency", arguments={
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
            "dep_name": "paymentsdk",
        }),
        AgentDecision(tool_name="subagents.spawn_source_researcher", arguments={
            "task": "Research paymentsdk v2 and reject contradictory weak sources",
            "budget_steps": 20,
        }),
        AgentDecision(tool_name="research.extract_source_cards", arguments={
            "corpus_dir": corpus_dir,
        }),
        AgentDecision(tool_name="research.rank_sources", arguments={
            "source_cards": ref("research.extract_source_cards", "source_cards"),
            "authority_threshold": 0.75,
        }),
        AgentDecision(tool_name="research.extract_claims", arguments={
            "source_cards": ref("research.rank_sources", "accepted"),
        }),
        AgentDecision(tool_name="migration.extract_rules", arguments={
            "claims": ref("research.extract_claims", "claims"),
            "dependency_name": "paymentsdk",
        }),
        AgentDecision(tool_name="migration.classify_breaking_changes", arguments={
            "rules": ref("migration.extract_rules", "rules"),
        }),
        AgentDecision(tool_name="repo.search_text", arguments={
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
            "pattern": "paymentsdk",
        }),
        AgentDecision(tool_name="symbols.find_imports", arguments={
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
            "module_name": "paymentsdk",
        }),
        AgentDecision(tool_name="symbols.find_call_sites", arguments={
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
            "function_name": "charge",
        }),
        AgentDecision(tool_name="migration.build_impact_graph", arguments={
            "rules": ref("migration.extract_rules", "rules"),
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
        }),
        AgentDecision(tool_name="tests.detect_commands", arguments={
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
        }),
        AgentDecision(tool_name="migration.generate_recipe", arguments={
            "rules": ref("migration.extract_rules", "rules"),
            "claims": ref("research.extract_claims", "claims"),
            "impact_graph": ref("migration.build_impact_graph", "impact_graph"),
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
        }),
        AgentDecision(tool_name="migration.validate_recipe", arguments={
            "recipe": ref("migration.generate_recipe", "recipe"),
            "rules": ref("migration.extract_rules", "rules"),
            "claims": ref("research.extract_claims", "claims"),
            "source_cards": ref("research.rank_sources", "accepted"),
            "impact_graph": ref("migration.build_impact_graph", "impact_graph"),
        }),
        AgentDecision(tool_name="migration.apply_recipe", arguments={
            "recipe": ref("migration.generate_recipe", "recipe"),
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
            "validation_token": ref("migration.validate_recipe", "validation_token"),
        }),
        AgentDecision(tool_name="tests.run_unit_tests", arguments={
            "command": test_command,
            "environment": {"PYTHONPATH": ".evidiff_support:."},
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
        }),
        AgentDecision(tool_name="tests.build_verification_report", arguments={
            "command_result": ref("tests.run_unit_tests", ""),
            "applied_hunks": ref("migration.apply_recipe", "applied_hunks"),
        }),
        AgentDecision(tool_name="tests.analyze_failures", arguments={
            "test_output": ref("tests.run_unit_tests", "stdout"),
            "exit_code": ref("tests.run_unit_tests", "exit_code"),
        }),
        AgentDecision(tool_name="report.build_evidence_graph", arguments={
            "source_cards": ref("research.rank_sources", "accepted"),
            "claims": ref("research.extract_claims", "claims"),
            "rules": ref("migration.extract_rules", "rules"),
            "impact_graph": ref("migration.build_impact_graph", "impact_graph"),
            "recipe": ref("migration.generate_recipe", "recipe"),
            "applied_hunks": ref("migration.apply_recipe", "applied_hunks"),
            "verification_report": ref("tests.build_verification_report", "verification_report"),
        }),
        AgentDecision(tool_name="migration.review_patch_links", arguments={
            "recipe": ref("migration.generate_recipe", "recipe"),
            "evidence_graph": ref("report.build_evidence_graph", "evidence_graph"),
            "applied_hunks": ref("migration.apply_recipe", "applied_hunks"),
            "verification_report": ref("tests.build_verification_report", "verification_report"),
        }),
        AgentDecision(tool_name="subagents.spawn_migration_reviewer", arguments={
            "task": "Independently inspect the evidence-locked paymentsdk migration",
            "budget_steps": 15,
            "recipe": ref("migration.generate_recipe", "recipe"),
            "evidence_graph": ref("report.build_evidence_graph", "evidence_graph"),
            "applied_hunks": ref("migration.apply_recipe", "applied_hunks"),
            "verification_report": ref("tests.build_verification_report", "verification_report"),
        }),
        AgentDecision(tool_name="report.write_evidence_graph", arguments={
            "evidence_graph": ref("report.build_evidence_graph", "evidence_graph"),
            "output_path": f"{artifact_root.rstrip('/')}/evidence_graph.json",
        }),
        AgentDecision(tool_name="report.write_pr_dossier", arguments={
            "summary": "Migrate paymentsdk v1.4.0 to v2.0.0",
            "dependency_change": "paymentsdk 1.4.0 -> 2.0.0",
            "accepted_sources": ref("research.rank_sources", "accepted"),
            "rejected_sources": ref("research.rank_sources", "rejected"),
            "claims": ref("research.extract_claims", "claims"),
            "migration_rules": ref("migration.extract_rules", "rules"),
            "impact_graph": ref("migration.build_impact_graph", "impact_graph"),
            "recipe": ref("migration.generate_recipe", "recipe"),
            "applied_hunks": ref("migration.apply_recipe", "applied_hunks"),
            "evidence_graph": ref("report.build_evidence_graph", "evidence_graph"),
            "verification_report": ref("tests.build_verification_report", "verification_report"),
            "review_verdict": ref("subagents.spawn_migration_reviewer", "review_verdict"),
            "review_child_run_id": ref("subagents.spawn_migration_reviewer", "child_run_id"),
            "review_result_artifact_id": ref(
                "subagents.spawn_migration_reviewer", "envelope.result_artifact_id"
            ),
            "output_path": f"{artifact_root.rstrip('/')}/migration_dossier.md",
        }),
        AgentDecision(final=FinalResult(
            summary="Migration complete with real patch, verification, evidence graph, and dossier",
            status="completed",
        )),
    ]


def pydantic_v2_migration_script(
    *,
    source_repo: str = "tests/fixtures/pydantic_v1_app",
    corpus_dir: str = "tests/fixtures/upstream/pydantic_v2",
    artifact_root: str = "artifacts/runs/demo_pydantic",
    test_command: str | None = None,
) -> list[AgentDecision]:
    """A deterministic trajectory for the pydantic v1 -> v2 migration."""
    workspace = f"{artifact_root.rstrip('/')}/workspace/repo"
    test_command = test_command or f"{sys.executable} -m pytest -q"
    return [
        AgentDecision(tool_name="repo.prepare_workspace", arguments={
            "source_repo": source_repo,
            "workspace_root": workspace,
            "dependency_name": "pydantic",
        }),
        AgentDecision(tool_name="dependency.read_manifest", arguments={
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
            "manifest_name": "requirements.txt",
        }),
        AgentDecision(tool_name="dependency.locate_dependency", arguments={
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
            "dep_name": "pydantic",
        }),
        AgentDecision(tool_name="subagents.spawn_source_researcher", arguments={
            "task": "Research pydantic v2 and reject contradictory weak sources",
            "budget_steps": 20,
        }),
        AgentDecision(tool_name="research.extract_source_cards", arguments={
            "corpus_dir": corpus_dir,
        }),
        AgentDecision(tool_name="research.rank_sources", arguments={
            "source_cards": ref("research.extract_source_cards", "source_cards"),
            "authority_threshold": 0.75,
        }),
        AgentDecision(tool_name="research.extract_claims", arguments={
            "source_cards": ref("research.rank_sources", "accepted"),
        }),
        AgentDecision(tool_name="migration.extract_rules", arguments={
            "claims": ref("research.extract_claims", "claims"),
            "dependency_name": "pydantic",
        }),
        AgentDecision(tool_name="migration.classify_breaking_changes", arguments={
            "rules": ref("migration.extract_rules", "rules"),
        }),
        AgentDecision(tool_name="repo.search_text", arguments={
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
            "pattern": "pydantic",
        }),
        AgentDecision(tool_name="migration.build_impact_graph", arguments={
            "rules": ref("migration.extract_rules", "rules"),
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
        }),
        AgentDecision(tool_name="tests.detect_commands", arguments={
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
        }),
        AgentDecision(tool_name="migration.generate_recipe", arguments={
            "rules": ref("migration.extract_rules", "rules"),
            "claims": ref("research.extract_claims", "claims"),
            "impact_graph": ref("migration.build_impact_graph", "impact_graph"),
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
            "dependency_name": "pydantic",
        }),
        AgentDecision(tool_name="migration.validate_recipe", arguments={
            "recipe": ref("migration.generate_recipe", "recipe"),
            "rules": ref("migration.extract_rules", "rules"),
            "claims": ref("research.extract_claims", "claims"),
            "source_cards": ref("research.rank_sources", "accepted"),
            "impact_graph": ref("migration.build_impact_graph", "impact_graph"),
        }),
        AgentDecision(tool_name="migration.apply_recipe", arguments={
            "recipe": ref("migration.generate_recipe", "recipe"),
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
            "validation_token": ref("migration.validate_recipe", "validation_token"),
        }),
        AgentDecision(tool_name="tests.run_unit_tests", arguments={
            "command": test_command,
            "environment": {"PYTHONPATH": ".evidiff_support:."},
            "repo_root": ref("repo.prepare_workspace", "workspace_root"),
        }),
        AgentDecision(tool_name="tests.build_verification_report", arguments={
            "command_result": ref("tests.run_unit_tests", ""),
            "applied_hunks": ref("migration.apply_recipe", "applied_hunks"),
        }),
        AgentDecision(tool_name="tests.analyze_failures", arguments={
            "test_output": ref("tests.run_unit_tests", "stdout"),
            "exit_code": ref("tests.run_unit_tests", "exit_code"),
        }),
        AgentDecision(tool_name="report.build_evidence_graph", arguments={
            "source_cards": ref("research.rank_sources", "accepted"),
            "claims": ref("research.extract_claims", "claims"),
            "rules": ref("migration.extract_rules", "rules"),
            "impact_graph": ref("migration.build_impact_graph", "impact_graph"),
            "recipe": ref("migration.generate_recipe", "recipe"),
            "applied_hunks": ref("migration.apply_recipe", "applied_hunks"),
            "verification_report": ref("tests.build_verification_report", "verification_report"),
        }),
        AgentDecision(tool_name="migration.review_patch_links", arguments={
            "recipe": ref("migration.generate_recipe", "recipe"),
            "evidence_graph": ref("report.build_evidence_graph", "evidence_graph"),
            "applied_hunks": ref("migration.apply_recipe", "applied_hunks"),
            "verification_report": ref("tests.build_verification_report", "verification_report"),
        }),
        AgentDecision(tool_name="subagents.spawn_migration_reviewer", arguments={
            "task": "Independently inspect the evidence-locked pydantic migration",
            "budget_steps": 15,
            "recipe": ref("migration.generate_recipe", "recipe"),
            "evidence_graph": ref("report.build_evidence_graph", "evidence_graph"),
            "applied_hunks": ref("migration.apply_recipe", "applied_hunks"),
            "verification_report": ref("tests.build_verification_report", "verification_report"),
        }),
        AgentDecision(tool_name="report.write_evidence_graph", arguments={
            "evidence_graph": ref("report.build_evidence_graph", "evidence_graph"),
            "output_path": f"{artifact_root.rstrip('/')}/evidence_graph.json",
        }),
        AgentDecision(tool_name="report.write_pr_dossier", arguments={
            "summary": "Migrate pydantic v1 API to v2 method names",
            "dependency_change": "pydantic >=1.10.0,<2.0.0 -> >=2.0.0",
            "accepted_sources": ref("research.rank_sources", "accepted"),
            "rejected_sources": ref("research.rank_sources", "rejected"),
            "claims": ref("research.extract_claims", "claims"),
            "migration_rules": ref("migration.extract_rules", "rules"),
            "impact_graph": ref("migration.build_impact_graph", "impact_graph"),
            "recipe": ref("migration.generate_recipe", "recipe"),
            "applied_hunks": ref("migration.apply_recipe", "applied_hunks"),
            "evidence_graph": ref("report.build_evidence_graph", "evidence_graph"),
            "verification_report": ref("tests.build_verification_report", "verification_report"),
            "review_verdict": ref("subagents.spawn_migration_reviewer", "review_verdict"),
            "review_child_run_id": ref("subagents.spawn_migration_reviewer", "child_run_id"),
            "review_result_artifact_id": ref(
                "subagents.spawn_migration_reviewer", "envelope.result_artifact_id"
            ),
            "output_path": f"{artifact_root.rstrip('/')}/migration_dossier.md",
        }),
        AgentDecision(final=FinalResult(
            summary="Pydantic v1->v2 migration complete with real patch, verification, evidence graph, and dossier",
            status="completed",
        )),
    ]
