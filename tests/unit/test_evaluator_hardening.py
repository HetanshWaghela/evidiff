"""Evaluator hardening tests for submission-critical proof requirements."""

from __future__ import annotations

import hashlib
import json

from evidiff.evaluators.cases import EvalCase
from evidiff.evaluators.metrics import (
    AppliedPatchValidator,
    ArtifactIntegrityValidator,
    ChildResultValidator,
    EvidencePathValidator,
    SourceRankingValidator,
    SubagentScopeValidator,
    ToolVisibilityValidator,
    VerificationValidator,
)
from evidiff.evaluators.runner import EvalRunner
from evidiff.runtime.registry import ToolRegistry


def _full_graph() -> dict:
    kinds = [
        ("source_1", "source_card", {"accepted": True}),
        ("claim_1", "claim", {}),
        ("rule_1", "rule", {}),
        ("usage_1", "usage_match", {}),
        ("plan_1", "patch_hunk_plan", {}),
        ("hunk_1", "applied_patch_hunk", {}),
        ("verify_1", "verification_result", {"passed": True}),
    ]
    edge_types = ["supports", "supports", "matches", "plans", "changes", "verifies"]
    return {
        "nodes": [
            {"id": node_id, "kind": kind, "data": data}
            for node_id, kind, data in kinds
        ],
        "edges": [
            {
                "source_id": kinds[index][0],
                "target_id": kinds[index + 1][0],
                "edge_type": edge_types[index],
            }
            for index in range(len(kinds) - 1)
        ],
    }


def _applied_patch() -> dict:
    return {
        "hunks": [
            {
                "id": "hunk_1",
                "file_path": "app/payments.py",
                "unified_diff": "- charge(...)\n+ client.charges.create(...)",
            }
        ],
        "files_changed": ["app/payments.py"],
    }


def _verification_report() -> dict:
    return {
        "passed": True,
        "commands_run": [
            {
                "command": "python -m pytest",
                "exit_code": 0,
                "stdout": "4 passed",
                "stderr": "",
            }
        ],
    }


def _events() -> list[dict]:
    events: list[dict] = []
    for tool_name in [
        "research.extract_source_cards",
        "migration.extract_rules",
        "migration.validate_recipe",
        "migration.apply_recipe",
    ]:
        events.extend([
            {
                "event_type": "model.call",
                "run_id": "parent",
                "visible_tool_names": [tool_name],
            },
            {
                "event_type": "tool.call",
                "run_id": "parent",
                "tool_name": tool_name,
            },
        ])
    events.extend([
        {
            "event_type": "subagent.spawned",
            "run_id": "parent",
            "child_run_id": "child_1",
            "agent_name": "migration_reviewer",
            "allowed_tools": ["report.read_evidence_graph"],
        },
        {
            "event_type": "subagent.result",
            "run_id": "parent",
            "child_run_id": "child_1",
            "agent_name": "migration_reviewer",
            "final_status": "completed",
            "tool_call_count": 1,
            "result_artifact_id": "child_result_1",
        },
        {
            "event_type": "subagent.spawned",
            "run_id": "parent",
            "child_run_id": "child_2",
            "agent_name": "source_researcher",
            "allowed_tools": ["research.rank_sources"],
        },
        {
            "event_type": "subagent.result",
            "run_id": "parent",
            "child_run_id": "child_2",
            "agent_name": "source_researcher",
            "final_status": "completed",
            "tool_call_count": 1,
            "result_artifact_id": "child_result_2",
        },
        {
            "event_type": "tool.result",
            "run_id": "parent",
            "tool_name": "tests.run_unit_tests",
            "result": {"output": {"exit_code": 0, "passed": True, "stdout": "4 passed"}},
        },
        {
            "event_type": "tool.result",
            "run_id": "parent",
            "tool_name": "tests.build_verification_report",
            "result": {"output": {"verification_report": _verification_report()}},
        },
    ])
    return events


def _proven_trace() -> dict:
    content = json.dumps({"recommendation": "accept"}, sort_keys=True)
    content_hash = hashlib.sha256(content.encode()).hexdigest()[:16]
    return {
        "tool_calls": [
            "research.extract_source_cards",
            "migration.extract_rules",
            "migration.validate_recipe",
            "migration.apply_recipe",
        ],
        "state_sequence": ["init", "discover_repo"],
        "tool_call_count": 20,
        "subagent_count": 2,
        "has_context_compaction": True,
        "events": _events(),
        "child_events": {
            "child_1": [
                {
                    "event_type": "tool.call",
                    "run_id": "child_1",
                    "parent_run_id": "parent",
                    "tool_name": "report.read_evidence_graph",
                }
            ],
            "child_2": [
                {
                    "event_type": "tool.call",
                    "run_id": "child_2",
                    "parent_run_id": "parent",
                    "tool_name": "research.rank_sources",
                }
            ]
        },
        "child_results": [
            {
                "child_run_id": "child_1",
                "final_status": "completed",
                "result_artifact_id": "child_result_1",
            },
            {
                "child_run_id": "child_2",
                "final_status": "completed",
                "result_artifact_id": "child_result_2",
            },
        ],
        "accepted_sources": [
            {
                "id": "source_1",
                "title": "Official migration guide",
                "url": "fixture://paymentsdk_v2/migration_guide.md",
            }
        ],
        "rejected_sources": [
            {
                "title": "Stale blog",
                "url": "fixture://paymentsdk_v2/stale_blog.md",
                "rejection_reason": "lower authority than official guide",
            }
        ],
        "migration_rules": [{"id": "paymentsdk-charge-client-create"}],
        "usage_matches": [
            {"id": "usage_1", "file_path": "app/payments.py", "symbol": "charge"}
        ],
        "changed_files": ["app/payments.py"],
        "risk_category": "proven",
        "evidence_graph": _full_graph(),
        "applied_patch": _applied_patch(),
        "verification_report": _verification_report(),
        "dossier": {
            "impact_graph_artifact_id": "graph_1",
            "verification_report_id": "verify_artifact_1",
            "patch_summary": [
                {
                    "hunk_id": "hunk_1",
                    "verification_refs": ["verify_artifact_1"],
                }
            ],
        },
        "available_artifacts": {
            "graph_1": {"content_hash": "abc123"},
            "verify_artifact_1": {"content_hash": "def456"},
            "child_result_1": {"content_hash": content_hash, "content": content},
            "child_result_2": {"content_hash": content_hash, "content": content},
        },
    }


class TestEvidencePathHardening:
    def test_accepts_full_source_to_verification_path(self) -> None:
        result = EvidencePathValidator().validate(
            [],
            [],
            evidence_graph=_full_graph(),
            applied_patch=_applied_patch(),
            require_full_path=True,
        )
        assert result.passed

    def test_rejects_path_that_stops_at_patch_plan(self) -> None:
        graph = _full_graph()
        graph["nodes"] = graph["nodes"][:5]
        graph["edges"] = graph["edges"][:4]

        result = EvidencePathValidator().validate(
            [],
            [],
            evidence_graph=graph,
            applied_patch=_applied_patch(),
            require_full_path=True,
        )

        assert not result.passed
        assert any("hunk_1" in violation for violation in result.violations)

    def test_rejects_empty_graph_in_strict_mode(self) -> None:
        result = EvidencePathValidator().validate(
            [],
            [],
            evidence_graph={"nodes": [], "edges": []},
            applied_patch=_applied_patch(),
            require_full_path=True,
        )
        assert not result.passed
        assert "Evidence graph is empty" in result.violations

    def test_rejects_wrong_semantic_edge_type(self) -> None:
        graph = _full_graph()
        graph["edges"][4]["edge_type"] = "challenges"
        result = EvidencePathValidator().validate(
            [],
            [],
            evidence_graph=graph,
            applied_patch=_applied_patch(),
            require_full_path=True,
        )
        assert not result.passed


class TestToolVisibilityHardening:
    def test_uses_preceding_model_call_visibility(self) -> None:
        result = ToolVisibilityValidator(ToolRegistry()).validate(
            ["init"],
            ["research.extract_source_cards"],
            events=_events()[:2],
        )
        assert result.passed

    def test_rejects_tool_hidden_from_model(self) -> None:
        events = _events()[:2]
        events[0]["visible_tool_names"] = ["research.rank_sources"]
        result = ToolVisibilityValidator(ToolRegistry()).validate(
            ["init"],
            ["research.extract_source_cards"],
            events=events,
        )
        assert not result.passed
        assert any("not visible" in violation for violation in result.violations)

    def test_strict_mode_rejects_missing_event_visibility_data(self) -> None:
        result = ToolVisibilityValidator(ToolRegistry()).validate(
            ["init"],
            ["dependency.read_manifest"],
            events=[],
            require_event_data=True,
        )
        assert not result.passed


class TestSubagentScopeHardening:
    def test_accepts_child_tool_in_spawn_allowlist(self) -> None:
        result = SubagentScopeValidator().validate(
            _events(),
            child_events={
                "child_1": [
                    {
                        "event_type": "tool.call",
                        "run_id": "child_1",
                        "tool_name": "report.read_evidence_graph",
                    }
                ],
                "child_2": [
                    {
                        "event_type": "tool.call",
                        "run_id": "child_2",
                        "tool_name": "research.rank_sources",
                    }
                ],
            },
        )
        assert result.passed

    def test_rejects_child_tool_outside_spawn_allowlist(self) -> None:
        result = SubagentScopeValidator().validate(
            _events(),
            child_events={
                "child_1": [
                    {
                        "event_type": "tool.call",
                        "run_id": "child_1",
                        "tool_name": "migration.apply_patch",
                    }
                ]
            },
        )
        assert not result.passed
        assert any("not allowed" in violation for violation in result.violations)

    def test_rejects_unauthorized_execution_from_spawn_tool_result(self) -> None:
        event = {
            "event_type": "tool.result",
            "tool_name": "subagents.spawn_migration_reviewer",
            "result": {
                "output": {
                    "envelope": {
                        "child_run_id": "child_1",
                        "agent_name": "migration_reviewer",
                        "allowed_tools": ["report.read_evidence_graph"],
                    },
                    "result": {
                        "tool_executions": [{"tool_name": "migration.apply_patch"}]
                    },
                }
            },
        }
        result = SubagentScopeValidator().validate([event])
        assert not result.passed
        assert any("not allowed" in violation for violation in result.violations)


class TestArtifactIntegrityHardening:
    def test_accepts_resolved_reference_with_matching_hash(self) -> None:
        content = '{"ok": true}'
        content_hash = hashlib.sha256(content.encode()).hexdigest()[:16]
        result = ArtifactIntegrityValidator().validate(
            {"verification_report_id": "verify_1"},
            {"verify_1": {"content_hash": content_hash, "content": content}},
        )
        assert result.passed

    def test_rejects_missing_reference(self) -> None:
        result = ArtifactIntegrityValidator().validate(
            {"verification_report_id": "verify_1"},
            {},
        )
        assert not result.passed
        assert "Missing artifact ref: verify_1" in result.violations

    def test_rejects_tampered_artifact_content(self) -> None:
        result = ArtifactIntegrityValidator().validate(
            {"verification_report_id": "verify_1"},
            {"verify_1": {"content_hash": "deadbeef", "content": '{"ok": true}'}},
        )
        assert not result.passed
        assert any("hash mismatch" in violation for violation in result.violations)

    def test_does_not_trust_claimed_actual_hash_over_content(self) -> None:
        result = ArtifactIntegrityValidator().validate(
            {"verification_report_id": "verify_1"},
            {
                "verify_1": {
                    "content_hash": "deadbeef",
                    "actual_hash": "deadbeef",
                    "content": '{"tampered": true}',
                }
            },
        )
        assert not result.passed

    def test_rejects_manifest_entry_with_missing_file(self) -> None:
        result = ArtifactIntegrityValidator().validate(
            {"verification_report_id": "verify_1"},
            {
                "verify_1": {
                    "content_hash": "deadbeef",
                    "path": "verification/verify_1.json",
                    "file_missing": True,
                }
            },
        )
        assert not result.passed
        assert "Artifact file is missing: verify_1" in result.violations


class TestProofArtifactHardening:
    def test_rejects_empty_applied_patch(self) -> None:
        result = AppliedPatchValidator().validate({})
        assert not result.passed

    def test_rejects_patch_hunk_without_diff(self) -> None:
        patch = {"hunks": [{"id": "hunk_1", "file_path": "app/payments.py"}]}
        result = AppliedPatchValidator().validate(patch)
        assert not result.passed
        assert any("diff" in violation for violation in result.violations)

    def test_rejects_synthetic_verification(self) -> None:
        result = VerificationValidator().validate({"passed": True}, require_passed=True)
        assert not result.passed
        assert any("command results" in violation for violation in result.violations)

    def test_accepts_real_passing_verification(self) -> None:
        result = VerificationValidator().validate(
            _verification_report(),
            require_passed=True,
        )
        assert result.passed

    def test_strict_verification_requires_execution_event(self) -> None:
        result = VerificationValidator().validate(
            _verification_report(),
            require_passed=True,
            events=[],
            require_event_provenance=True,
        )
        assert not result.passed
        assert any("test-execution" in violation for violation in result.violations)

    def test_rejects_missing_child_result(self) -> None:
        events = [event for event in _events() if event["event_type"] != "subagent.result"]
        result = ChildResultValidator().validate(events, [], require_results=True)
        assert not result.passed
        assert any("Missing result" in violation for violation in result.violations)


class TestStaleSourceRejection:
    def test_requires_forbidden_source_to_be_explicitly_rejected(self) -> None:
        result = SourceRankingValidator().validate(
            accepted_sources=[],
            rejected_sources=[],
            forbidden_sources=["stale_blog"],
        )
        assert not result.passed
        assert any("not explicitly rejected" in violation for violation in result.violations)

    def test_requires_auditable_rejection_reason(self) -> None:
        result = SourceRankingValidator().validate(
            accepted_sources=[],
            rejected_sources=[{"title": "Stale Blog", "url": "fixture://stale_blog.md"}],
            forbidden_sources=["stale_blog"],
        )
        assert not result.passed
        assert any("no reason" in violation for violation in result.violations)


class TestStrictEvalRunner:
    def test_proven_trace_passes_all_hardened_checks(self) -> None:
        case = EvalCase(
            id="paymentsdk_v2",
            expected_sources=["migration_guide.md"],
            expected_rules=["paymentsdk-charge-client-create"],
            expected_usage_matches=["app/payments.py:charge"],
            expected_changed_files=["app/payments.py"],
            forbidden_sources=["stale_blog"],
            expected_risk_category="proven",
        )

        result = EvalRunner(ToolRegistry()).run_case(case, _proven_trace())

        assert result.passed, result.details

    def test_proven_trace_fails_when_verification_is_hardcoded(self) -> None:
        trace = _proven_trace()
        trace["verification_report"] = {"passed": True}
        case = EvalCase(
            id="paymentsdk_v2",
            expected_changed_files=["app/payments.py"],
            expected_risk_category="proven",
        )

        result = EvalRunner(ToolRegistry()).run_case(case, trace)

        assert not result.passed
        verification = next(
            validation
            for validation in result.validations
            if validation.check_name == "real_verification"
        )
        assert not verification.passed

    def test_derives_proof_objects_from_tool_result_events(self) -> None:
        trace = _proven_trace()
        for key in [
            "accepted_sources",
            "rejected_sources",
            "migration_rules",
            "usage_matches",
            "changed_files",
            "risk_category",
            "evidence_graph",
            "applied_patch",
            "verification_report",
            "dossier",
        ]:
            trace.pop(key)

        trace["events"].extend([
            {
                "event_type": "tool.result",
                "tool_name": "research.rank_sources",
                "result": {
                    "output": {
                        "accepted": [
                            {
                                "title": "Official migration guide",
                                "url": "fixture://paymentsdk_v2/migration_guide.md",
                            }
                        ],
                        "rejected": [],
                    }
                },
            },
            {
                "event_type": "tool.result",
                "tool_name": "migration.extract_rules",
                "result": {
                    "output": {
                        "rules": [{"id": "paymentsdk-charge-client-create"}]
                    }
                },
            },
            {
                "event_type": "tool.result",
                "tool_name": "migration.build_impact_graph",
                "result": {
                    "output": {
                        "impact_graph": {
                            "usage_matches": [
                                {
                                    "file_path": "app/payments.py",
                                    "symbol": "charge",
                                }
                            ]
                        }
                    }
                },
            },
            {
                "event_type": "tool.result",
                "tool_name": "migration.apply_recipe",
                "result": {
                    "output": {
                        "files_changed": ["app/payments.py"],
                        "applied_hunks": _applied_patch()["hunks"],
                    }
                },
            },
            {
                "event_type": "tool.result",
                "tool_name": "tests.build_verification_report",
                "result": {"output": {"verification_report": _verification_report()}},
            },
            {
                "event_type": "tool.result",
                "tool_name": "report.build_evidence_graph",
                "result": {"output": {"evidence_graph": _full_graph()}},
            },
            {
                "event_type": "tool.result",
                "tool_name": "report.write_pr_dossier",
                "result": {
                    "output": {
                        "risk_category": "proven",
                        "dossier": {
                            "risk_category": "proven",
                            "impact_graph_artifact_id": "graph_1",
                            "verification_report_id": "verify_artifact_1",
                        },
                    }
                },
            },
        ])
        case = EvalCase(
            id="paymentsdk_v2",
            expected_sources=["migration_guide.md"],
            expected_rules=["paymentsdk-charge-client-create"],
            expected_usage_matches=["app/payments.py:charge"],
            expected_changed_files=["app/payments.py"],
            expected_risk_category="proven",
        )

        result = EvalRunner(ToolRegistry()).run_case(case, trace)

        assert result.passed, result.details
