"""Deterministic scripted runs for the paymentsdk_v2 migration demo."""

from __future__ import annotations

from evidiff.runtime.model_client import AgentDecision, FinalResult


def subagent_child_script(agent_name: str, task: str) -> list[AgentDecision]:
    """Small deterministic child trajectories for the demo subagents."""
    if agent_name == "source_researcher":
        return [
            AgentDecision(
                tool_name="research.extract_source_cards",
                arguments={"corpus_dir": "tests/fixtures/upstream/paymentsdk_v2"},
            ),
            AgentDecision(
                tool_name="research.rank_sources",
                arguments={
                    "source_cards": {
                        "$from_tool": "research.extract_source_cards",
                        "path": "output.source_cards",
                    },
                    "authority_threshold": 0.75,
                },
            ),
            AgentDecision(
                final=FinalResult(
                    summary=f"{task}: source research complete",
                    status="completed",
                )
            ),
        ]

    if agent_name == "migration_reviewer":
        return [
            AgentDecision(
                tool_name="repo.git_diff",
                arguments={"repo_root": "tests/fixtures/shop_app"},
            ),
            AgentDecision(
                tool_name="migration.review_patch_links",
                arguments={
                    "recipe": {
                        "hunk_plans": [
                            {
                                "id": "review_hunk_1",
                                "file_path": "app/payments.py",
                                "usage_match_ids": ["review_usage_1"],
                                "migration_rule_ids": ["review_rule_1"],
                                "strategy": "mechanical_replace",
                                "rationale": "review evidence links",
                            }
                        ]
                    }
                },
            ),
            AgentDecision(
                final=FinalResult(
                    summary=f"{task}: migration review complete",
                    status="completed",
                )
            ),
        ]

    return [
        AgentDecision(
            final=FinalResult(
                summary=f"{task}: no child script configured",
                status="completed",
            )
        )
    ]


def paymentsdk_v2_migration_script() -> list[AgentDecision]:
    """Scripted decision sequence for the paymentsdk v1 -> v2 migration.

    Uses $from_tool references to prove composition chains:
    - source cards -> rank sources
    - accepted source cards -> migration rules
    - rules + usage matches -> impact graph
    - impact graph -> recipe
    - recipe -> validation -> apply/review/dossier
    """
    return [
        # 1. Discover repo
        AgentDecision(
            tool_name="dependency.read_manifest",
            arguments={"repo_root": "tests/fixtures/shop_app", "manifest_name": "requirements.txt"},
        ),
        # 2. Locate dependency
        AgentDecision(
            tool_name="dependency.locate_dependency",
            arguments={"repo_root": "tests/fixtures/shop_app", "dep_name": "paymentsdk"},
        ),
        # 3. Spawn source researcher subagent
        AgentDecision(
            tool_name="subagents.spawn_source_researcher",
            arguments={
                "task": "Research paymentsdk v2 migration from upstream corpus",
                "input_artifact_ids": [],
                "budget_steps": 20,
            },
        ),
        # 4. Extract source cards from upstream corpus
        AgentDecision(
            tool_name="research.extract_source_cards",
            arguments={"corpus_dir": "tests/fixtures/upstream/paymentsdk_v2"},
        ),
        # 5. Rank sources - compose from source cards
        AgentDecision(
            tool_name="research.rank_sources",
            arguments={
                "source_cards": {"$from_tool": "research.extract_source_cards", "path": "output.source_cards"},
                "authority_threshold": 0.75,
            },
        ),
        # 6. Extract rules - compose from source cards
        AgentDecision(
            tool_name="migration.extract_rules",
            arguments={
                "source_cards": {"$from_tool": "research.extract_source_cards", "path": "output.source_cards"},
                "dependency_name": "paymentsdk",
            },
        ),
        # 7. Classify breaking changes - compose from rules
        AgentDecision(
            tool_name="migration.classify_breaking_changes",
            arguments={
                "rules": {"$from_tool": "migration.extract_rules", "path": "output.rules"},
            },
        ),
        # 8. Search for old API usage
        AgentDecision(
            tool_name="repo.search_text",
            arguments={"repo_root": "tests/fixtures/shop_app", "pattern": "paymentsdk"},
        ),
        # 9. Find imports
        AgentDecision(
            tool_name="symbols.find_imports",
            arguments={"repo_root": "tests/fixtures/shop_app", "module_name": "paymentsdk"},
        ),
        # 10. Find call sites
        AgentDecision(
            tool_name="symbols.find_call_sites",
            arguments={"repo_root": "tests/fixtures/shop_app", "function_name": "charge"},
        ),
        # 11. Build impact graph - compose from rules and search results
        AgentDecision(
            tool_name="migration.build_impact_graph",
            arguments={
                "rules": {"$from_tool": "migration.extract_rules", "path": "output.rules"},
                "usage_matches": [],
                "repo_root": "tests/fixtures/shop_app",
            },
        ),
        # 12. Detect test commands
        AgentDecision(
            tool_name="tests.detect_commands",
            arguments={"repo_root": "tests/fixtures/shop_app"},
        ),
        # 13. Generate recipe - compose from rules and impact graph
        AgentDecision(
            tool_name="migration.generate_recipe",
            arguments={
                "rules": {"$from_tool": "migration.extract_rules", "path": "output.rules"},
                "impact_graph": {"$from_tool": "migration.build_impact_graph", "path": "output.impact_graph"},
            },
        ),
        # 14. Validate recipe - compose from generated recipe
        AgentDecision(
            tool_name="migration.validate_recipe",
            arguments={
                "recipe": {"$from_tool": "migration.generate_recipe", "path": "output.recipe"},
            },
        ),
        # 15. Apply recipe - compose from validated recipe
        AgentDecision(
            tool_name="migration.apply_recipe",
            arguments={
                "recipe": {"$from_tool": "migration.generate_recipe", "path": "output.recipe"},
                "repo_root": "tests/fixtures/shop_app",
            },
        ),
        # 16. Run tests
        AgentDecision(
            tool_name="tests.run_unit_tests",
            arguments={"command": "python -m pytest", "repo_root": "tests/fixtures/shop_app"},
        ),
        # 17. Analyze failures
        AgentDecision(
            tool_name="tests.analyze_failures",
            arguments={"test_output": "", "exit_code": 0},
        ),
        # 18. Git diff
        AgentDecision(
            tool_name="repo.git_diff",
            arguments={"repo_root": "tests/fixtures/shop_app"},
        ),
        # 19. Review patch links - compose from recipe
        AgentDecision(
            tool_name="migration.review_patch_links",
            arguments={
                "recipe": {"$from_tool": "migration.generate_recipe", "path": "output.recipe"},
            },
        ),
        # 20. Spawn migration reviewer subagent
        AgentDecision(
            tool_name="subagents.spawn_migration_reviewer",
            arguments={
                "task": "Review migration patch evidence links",
                "input_artifact_ids": [],
                "budget_steps": 15,
            },
        ),
        # 21. Write evidence graph
        AgentDecision(
            tool_name="report.write_evidence_graph",
            arguments={
                "evidence_graph": {"nodes": [], "edges": []},
                "output_path": "artifacts/runs/demo_paymentsdk/evidence_graph.json",
            },
        ),
        # 22. Write PR dossier - compose from recipe
        AgentDecision(
            tool_name="report.write_pr_dossier",
            arguments={
                "summary": "Migrate paymentsdk v1.4.0 to v2.0.0",
                "dependency_change": "paymentsdk 1.4.0 -> 2.0.0",
                "recipe": {"$from_tool": "migration.generate_recipe", "path": "output.recipe"},
                "verification_report": {"passed": True},
                "output_path": "artifacts/runs/demo_paymentsdk/migration_dossier.md",
            },
        ),
        # 23. Final
        AgentDecision(
            final=FinalResult(
                summary="Migration complete: paymentsdk v1.4.0 -> v2.0.0 with evidence-linked patch and dossier",
                status="completed",
            ),
        ),
    ]
