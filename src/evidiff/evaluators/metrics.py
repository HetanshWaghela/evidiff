"""Submission-critical trace validators for Evidiff evaluations."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, deque
from collections.abc import Iterable, Mapping
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from evidiff.runtime.registry import AgentState, ToolRegistry
from evidiff.runtime.state_machine import StateMachine


class ValidationResult(BaseModel):
    """Result of a validation check."""

    check_name: str
    passed: bool
    details: str = ""
    violations: list[str] = Field(default_factory=list)


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return {}


def _event_type(event: Any) -> str:
    value = _as_dict(event).get("event_type", "")
    return value.value if isinstance(value, Enum) else str(value)


def _normalise_kind(kind: Any) -> str:
    aliases = {
        "migration_claim": "claim",
        "migration_rule": "rule",
        "patch_hunk": "applied_patch_hunk",
        "hunk": "applied_patch_hunk",
        "verification": "verification_result",
    }
    value = str(kind or "")
    return aliases.get(value, value)


def _patch_hunks(applied_patch: Any) -> list[dict[str, Any]]:
    if isinstance(applied_patch, list):
        return [_as_dict(hunk) for hunk in applied_patch]

    patch = _as_dict(applied_patch)
    for key in ("hunks", "applied_hunks", "patch_hunks", "patch_summary"):
        value = patch.get(key)
        if isinstance(value, list):
            return [_as_dict(hunk) for hunk in value]
    return []


def _artifact_catalog(available_artifacts: Any) -> dict[str, dict[str, Any]]:
    if isinstance(available_artifacts, Mapping):
        return {
            str(artifact_id): _as_dict(metadata)
            for artifact_id, metadata in available_artifacts.items()
        }

    catalog: dict[str, dict[str, Any]] = {}
    if isinstance(available_artifacts, list):
        for artifact in available_artifacts:
            if isinstance(artifact, str):
                catalog[artifact] = {}
                continue
            metadata = _as_dict(artifact)
            artifact_id = metadata.get("artifact_id") or metadata.get("id")
            if artifact_id:
                catalog[str(artifact_id)] = metadata
    return catalog


def _collect_artifact_refs(value: Any, refs: set[str] | None = None) -> set[str]:
    refs = refs if refs is not None else set()
    if isinstance(value, Mapping):
        for key, child in value.items():
            is_single_ref = (
                key in {"artifact_id", "verification_report_id"}
                or key.endswith("_artifact_id")
            )
            is_multi_ref = (
                key in {"artifact_refs", "verification_refs"}
                or key.endswith("_artifact_ids")
            )
            if is_single_ref and isinstance(child, str) and child:
                refs.add(child)
            elif is_multi_ref and isinstance(child, list):
                refs.update(str(item) for item in child if item)
            else:
                _collect_artifact_refs(child, refs)
    elif isinstance(value, list):
        for child in value:
            _collect_artifact_refs(child, refs)
    elif hasattr(value, "model_dump"):
        _collect_artifact_refs(value.model_dump(), refs)
    return refs


class EvidencePathValidator:
    """Validate ordering and complete source-to-verification evidence paths."""

    REQUIRED_KINDS = [
        "source_card",
        "claim",
        "rule",
        "usage_match",
        "patch_hunk_plan",
        "applied_patch_hunk",
        "verification_result",
    ]
    REQUIRED_EDGE_TYPES = [
        "supports",
        "supports",
        "matches",
        "plans",
        "changes",
        "verifies",
    ]

    def validate(
        self,
        tool_names: list[str],
        events: list[dict],
        *,
        evidence_graph: dict[str, Any] | None = None,
        applied_patch: Any = None,
        require_full_path: bool = False,
    ) -> ValidationResult:
        """Check tool ordering and, in strict mode, every applied hunk's full path."""
        violations: list[str] = []
        self._validate_tool_order(tool_names, violations)

        graph = evidence_graph or self._graph_from_events(events)
        if require_full_path:
            violations.extend(self._validate_full_paths(graph, applied_patch))

        return ValidationResult(
            check_name="evidence_path_completeness",
            passed=not violations,
            details=(
                f"Checked {len(tool_names)} tools and "
                f"{len(_as_dict(graph).get('nodes', []))} graph nodes"
            ),
            violations=violations,
        )

    def _validate_tool_order(self, tool_names: list[str], violations: list[str]) -> None:
        order_constraints = [
            (
                "research.extract_source_cards",
                "migration.extract_rules",
                "Source extraction must happen before rule extraction",
            ),
            (
                "migration.validate_recipe",
                "migration.apply_recipe",
                "Recipe validation must happen before patch application",
            ),
            (
                "migration.validate_recipe",
                "migration.apply_patch",
                "Recipe validation must happen before patch application",
            ),
        ]
        for before, after, message in order_constraints:
            if before in tool_names and after in tool_names:
                if tool_names.index(before) > tool_names.index(after):
                    violations.append(message)

    def _graph_from_events(self, events: list[dict]) -> dict[str, Any]:
        for event in reversed(events):
            data = _as_dict(event)
            if data.get("tool_name") not in {
                "report.build_evidence_graph",
                "report.write_evidence_graph",
            }:
                continue
            candidates = [
                data.get("arguments", {}).get("evidence_graph"),
                data.get("result", {}).get("output", {}).get("evidence_graph"),
            ]
            for candidate in candidates:
                if isinstance(candidate, Mapping):
                    return dict(candidate)
        return {}

    def _validate_full_paths(self, graph: Any, applied_patch: Any) -> list[str]:
        graph_data = _as_dict(graph)
        nodes = [_as_dict(node) for node in graph_data.get("nodes", [])]
        edges = [_as_dict(edge) for edge in graph_data.get("edges", [])]
        violations: list[str] = []

        if not nodes or not edges:
            return ["Evidence graph is empty"]

        by_id = {str(node.get("id")): node for node in nodes if node.get("id")}
        adjacency: dict[str, list[tuple[str, str]]] = {}
        for edge in edges:
            source_id = edge.get("source_id") or edge.get("source")
            target_id = edge.get("target_id") or edge.get("target")
            edge_type = edge.get("edge_type") or edge.get("type")
            edge_type = edge_type.value if isinstance(edge_type, Enum) else str(edge_type or "")
            if not source_id or not target_id:
                violations.append("Evidence graph contains an edge without source and target IDs")
                continue
            if str(source_id) not in by_id or str(target_id) not in by_id:
                violations.append(
                    f"Evidence graph edge references missing node: {source_id} -> {target_id}"
                )
                continue
            adjacency.setdefault(str(source_id), []).append((str(target_id), edge_type))

        applied_hunk_ids = {
            str(hunk.get("id") or hunk.get("hunk_id"))
            for hunk in _patch_hunks(applied_patch)
            if hunk.get("id") or hunk.get("hunk_id")
        }
        if not applied_hunk_ids:
            applied_hunk_ids = {
                node_id
                for node_id, node in by_id.items()
                if _normalise_kind(node.get("kind")) == "applied_patch_hunk"
            }
        if not applied_hunk_ids:
            violations.append("No applied patch hunks are available for evidence validation")
            return violations

        source_ids = [
            node_id
            for node_id, node in by_id.items()
            if _normalise_kind(node.get("kind")) == "source_card"
            and _as_dict(node.get("data")).get("accepted", True) is not False
            and node.get("accepted", True) is not False
        ]
        if not source_ids:
            violations.append("Evidence graph has no accepted source card")
            return violations

        for hunk_id in sorted(applied_hunk_ids):
            if hunk_id not in by_id:
                violations.append(f"Applied hunk {hunk_id} is missing from evidence graph")
                continue
            if not any(
                self._has_required_path(source_id, hunk_id, by_id, adjacency)
                for source_id in source_ids
            ):
                violations.append(
                    f"Applied hunk {hunk_id} has no complete source-to-verification path"
                )
        return violations

    def _has_required_path(
        self,
        source_id: str,
        required_hunk_id: str,
        nodes: dict[str, dict[str, Any]],
        adjacency: dict[str, list[tuple[str, str]]],
    ) -> bool:
        queue: deque[tuple[str, int]] = deque([(source_id, 0)])
        visited: set[tuple[str, int]] = set()

        while queue:
            node_id, kind_index = queue.popleft()
            state = (node_id, kind_index)
            if state in visited:
                continue
            visited.add(state)

            required_kind = self.REQUIRED_KINDS[kind_index]
            if _normalise_kind(nodes[node_id].get("kind")) != required_kind:
                continue
            if required_kind == "applied_patch_hunk" and node_id != required_hunk_id:
                continue
            if kind_index == len(self.REQUIRED_KINDS) - 1:
                data = _as_dict(nodes[node_id].get("data"))
                return data.get("passed", True) is not False

            required_edge_type = self.REQUIRED_EDGE_TYPES[kind_index]
            for target_id, edge_type in adjacency.get(node_id, []):
                if edge_type == required_edge_type:
                    queue.append((target_id, kind_index + 1))

        return False


class StateMachineValidator:
    """Validate that state transitions are legal."""

    def __init__(self) -> None:
        self.sm = StateMachine()

    def validate(self, state_sequence: list[str]) -> ValidationResult:
        """Check state machine legality without crashing on malformed states."""
        violations: list[str] = []
        for index in range(len(state_sequence) - 1):
            try:
                from_state = AgentState(state_sequence[index])
                to_state = AgentState(state_sequence[index + 1])
            except ValueError as error:
                violations.append(f"Unknown agent state: {error}")
                continue
            if not self.sm.is_legal_transition(from_state, to_state):
                violations.append(f"Illegal transition: {from_state} -> {to_state}")

        return ValidationResult(
            check_name="state_machine_legality",
            passed=not violations,
            details=f"Checked {max(len(state_sequence) - 1, 0)} transitions",
            violations=violations,
        )


class ToolVisibilityValidator:
    """Validate each tool call against the model-visible tools and event state."""

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry
        self.sm = StateMachine()

    def validate(
        self,
        state_sequence: list[str],
        tool_names: list[str],
        events: list[dict] | None = None,
        *,
        require_event_data: bool = False,
    ) -> ValidationResult:
        """Check model-call visibility, state visibility, and registry membership."""
        if not events:
            if require_event_data:
                return ValidationResult(
                    check_name="tool_visibility",
                    passed=False,
                    details="No event-backed tool calls were available",
                    violations=["Tool visibility requires model.call and tool.call events"],
                )
            return self._validate_legacy_sequence(state_sequence, tool_names)

        violations: list[str] = []
        latest_visible: dict[str, set[str]] = {}
        current_state: dict[str, AgentState] = {}
        event_tool_names: list[str] = []

        for event in events:
            data = _as_dict(event)
            run_id = str(data.get("run_id", "parent"))
            event_type = _event_type(event)
            if event_type == "model.call":
                latest_visible[run_id] = {
                    str(name) for name in data.get("visible_tool_names", [])
                }
            elif event_type == "state.transition":
                try:
                    current_state[run_id] = AgentState(data.get("to_state"))
                except ValueError:
                    violations.append(f"Unknown event state: {data.get('to_state')}")
            elif event_type == "tool.call":
                tool_name = str(data.get("tool_name", ""))
                event_tool_names.append(tool_name)
                visible = latest_visible.get(run_id)
                if visible is None:
                    violations.append(f"Tool call {tool_name} has no preceding model.call event")
                elif tool_name not in visible:
                    violations.append(f"Tool {tool_name} was not visible to the model")

                state = current_state.get(run_id)
                if state is not None:
                    state_visible = self.sm.spec_for(state).visible_tool_names
                    if state_visible and tool_name not in state_visible:
                        violations.append(
                            f"Tool {tool_name} is not visible in state {state.value}"
                        )
                if self.registry.tool_count() and not self.registry.has(tool_name):
                    violations.append(f"Tool {tool_name} is absent from the registry")

        missing_events = Counter(tool_names) - Counter(event_tool_names)
        for tool_name, count in missing_events.items():
            violations.append(f"Trace is missing {count} tool.call event(s) for {tool_name}")

        return ValidationResult(
            check_name="tool_visibility",
            passed=not violations,
            details=f"Checked {len(event_tool_names)} event-backed tool calls",
            violations=violations,
        )

    def _validate_legacy_sequence(
        self,
        state_sequence: list[str],
        tool_names: list[str],
    ) -> ValidationResult:
        violations: list[str] = []
        for index, tool_name in enumerate(tool_names):
            if index >= len(state_sequence):
                break
            try:
                state = AgentState(state_sequence[index])
            except ValueError:
                violations.append(f"Unknown agent state: {state_sequence[index]}")
                continue
            visible = self.sm.spec_for(state).visible_tool_names
            if visible and tool_name not in visible:
                violations.append(f"Tool {tool_name} is not visible in state {state.value}")

        return ValidationResult(
            check_name="tool_visibility",
            passed=not violations,
            details=f"Checked {len(tool_names)} tools using legacy state sequence",
            violations=violations,
        )


class SubagentScopeValidator:
    """Validate child tool calls against allowed-tools metadata."""

    FORBIDDEN_BY_AGENT = {
        "source_researcher": ["repo.read_files", "repo.search_text", "migration.apply_patch"],
        "migration_reviewer": ["migration.apply_patch", "migration.apply_recipe"],
        "impact_analyst": ["migration.apply_patch"],
        "test_failure_analyst": ["migration.apply_patch"],
    }

    def validate(
        self,
        events: list[dict],
        child_events: Any = None,
    ) -> ValidationResult:
        """Check child calls against the allowlist captured when the child spawned."""
        violations: list[str] = []
        allowed_by_child: dict[str, set[str]] = {}
        agent_by_child: dict[str, str] = {}
        expected_calls_by_child: dict[str, int] = {}
        grouped_events = self._group_child_events(child_events)

        for event in events:
            data = _as_dict(event)
            if _event_type(event) == "subagent.spawned":
                child_id = str(data.get("child_run_id", ""))
                if child_id:
                    allowed_by_child[child_id] = {
                        str(name) for name in data.get("allowed_tools", [])
                    }
                    agent_by_child[child_id] = str(data.get("agent_name", ""))
                    expected_calls_by_child[child_id] = int(data.get("tool_call_count", 0))
            elif _event_type(event) == "subagent.result":
                child_id = str(data.get("child_run_id", ""))
                if child_id:
                    expected_calls_by_child[child_id] = int(
                        data.get("tool_call_count", 0)
                    )
            elif (
                _event_type(event) == "tool.result"
                and str(data.get("tool_name", "")).startswith("subagents.spawn")
            ):
                output = _as_dict(_as_dict(data.get("result")).get("output"))
                envelope = _as_dict(output.get("envelope"))
                payload = _as_dict(output.get("result"))
                child_id = str(envelope.get("child_run_id", ""))
                if child_id:
                    allowed_by_child[child_id] = {
                        str(name) for name in envelope.get("allowed_tools", [])
                    }
                    agent_by_child[child_id] = str(envelope.get("agent_name", ""))
                    expected_calls_by_child[child_id] = int(
                        envelope.get("tool_call_count", 0)
                    )
                    executions = payload.get("tool_executions", [])
                    if isinstance(executions, list):
                        grouped_events.setdefault(child_id, []).extend(
                            {
                                "event_type": "tool.call",
                                "run_id": child_id,
                                "parent_run_id": envelope.get("parent_run_id"),
                                "tool_name": _as_dict(execution).get("tool_name"),
                            }
                            for execution in executions
                            if _as_dict(execution).get("tool_name")
                        )

        for event in events:
            data = _as_dict(event)
            run_id = str(data.get("run_id", ""))
            if data.get("parent_run_id") and _event_type(event) == "tool.call":
                grouped_events.setdefault(run_id, []).append(data)

        for child_id, calls in grouped_events.items():
            allowed = allowed_by_child.get(child_id)
            if allowed is None:
                violations.append(f"Child {child_id} has tool events but no allowed-tools metadata")
                continue
            agent_name = agent_by_child.get(child_id, "")
            forbidden = set(self.FORBIDDEN_BY_AGENT.get(agent_name, []))
            for event in calls:
                if _event_type(event) != "tool.call":
                    continue
                tool_name = str(_as_dict(event).get("tool_name", ""))
                if tool_name not in allowed:
                    violations.append(f"Child {child_id} used tool not allowed by scope: {tool_name}")
                if tool_name in forbidden:
                    violations.append(
                        f"Child {child_id} ({agent_name}) used forbidden tool: {tool_name}"
                    )
        for child_id, expected_calls in expected_calls_by_child.items():
            actual_calls = sum(
                1
                for event in grouped_events.get(child_id, [])
                if _event_type(event) == "tool.call"
            )
            if expected_calls and actual_calls < expected_calls:
                violations.append(
                    f"Child {child_id} has {actual_calls} auditable tool calls; "
                    f"result reports {expected_calls}"
                )

        return ValidationResult(
            check_name="subagent_scope",
            passed=not violations,
            details=f"Checked {len(grouped_events)} child event streams",
            violations=violations,
        )

    def _group_child_events(self, child_events: Any) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = {}
        if isinstance(child_events, Mapping):
            for child_id, events in child_events.items():
                if isinstance(events, list):
                    grouped[str(child_id)] = [_as_dict(event) for event in events]
        elif isinstance(child_events, list):
            for child in child_events:
                data = _as_dict(child)
                child_id = data.get("child_run_id") or data.get("run_id")
                events = data.get("events", [])
                if child_id and isinstance(events, list):
                    grouped[str(child_id)] = [_as_dict(event) for event in events]
        return grouped


class ArtifactIntegrityValidator:
    """Validate that artifact references resolve and provided hashes match content."""

    def validate(
        self,
        dossier_data: dict,
        available_artifacts: Any,
        *,
        reference_data: Any = None,
    ) -> ValidationResult:
        """Check reference existence, parent references, and content hashes."""
        violations: list[str] = []
        catalog = _artifact_catalog(available_artifacts)
        refs = _collect_artifact_refs(dossier_data)
        if reference_data is not None:
            refs.update(_collect_artifact_refs(reference_data))

        for artifact_id in sorted(refs):
            if artifact_id not in catalog:
                violations.append(f"Missing artifact ref: {artifact_id}")

        for artifact_id, metadata in catalog.items():
            if metadata.get("path_escape"):
                violations.append(f"Artifact path escapes run root: {artifact_id}")
            if metadata.get("file_missing"):
                violations.append(f"Artifact file is missing: {artifact_id}")
            for parent_id in metadata.get("parent_artifact_ids", []):
                if str(parent_id) not in catalog:
                    violations.append(
                        f"Artifact {artifact_id} references missing parent: {parent_id}"
                    )
            expected_hash = metadata.get("content_hash") or metadata.get("sha256")
            actual_hash = metadata.get("actual_hash")
            if actual_hash and expected_hash and not self._hash_matches(
                str(expected_hash), str(actual_hash)
            ):
                violations.append(f"Artifact hash mismatch: {artifact_id}")
            if "content" in metadata and expected_hash:
                computed_hash = self._hash_content(metadata["content"])
                if not self._hash_matches(str(expected_hash), computed_hash):
                    violations.append(f"Artifact hash mismatch: {artifact_id}")

        return ValidationResult(
            check_name="artifact_integrity",
            passed=not violations,
            details=f"Checked {len(refs)} refs against {len(catalog)} artifacts",
            violations=violations,
        )

    def _hash_content(self, content: Any) -> str:
        if isinstance(content, bytes):
            payload = content
        elif isinstance(content, str):
            payload = content.encode()
        else:
            payload = json.dumps(
                content,
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            ).encode()
        return hashlib.sha256(payload).hexdigest()

    def _hash_matches(self, expected: str, actual: str) -> bool:
        return expected == actual or expected == actual[: len(expected)]


class AppliedPatchValidator:
    """Validate that a migration produced a non-empty, auditable applied patch."""

    def validate(
        self,
        applied_patch: Any,
        expected_changed_files: list[str] | None = None,
    ) -> ValidationResult:
        violations: list[str] = []
        patch = _as_dict(applied_patch)
        hunks = _patch_hunks(applied_patch)
        if not hunks:
            violations.append("Applied patch has no hunks")

        changed_files = {
            str(path) for path in patch.get("files_changed", []) if path
        }
        for hunk in hunks:
            hunk_id = str(hunk.get("id") or hunk.get("hunk_id") or "<unknown>")
            file_path = hunk.get("file_path")
            if file_path:
                changed_files.add(str(file_path))
            else:
                violations.append(f"Applied hunk {hunk_id} has no file path")
            if hunk.get("status") in {"failed", "rejected"}:
                violations.append(f"Applied hunk {hunk_id} has status {hunk.get('status')}")
            diff = hunk.get("unified_diff") or hunk.get("diff") or hunk.get("patch")
            if not isinstance(diff, str) or not diff.strip():
                violations.append(f"Applied hunk {hunk_id} has no non-empty diff")

        for expected_file in expected_changed_files or []:
            if expected_file not in changed_files:
                violations.append(f"Expected changed file is missing: {expected_file}")

        return ValidationResult(
            check_name="applied_patch",
            passed=not violations,
            details=f"Checked {len(hunks)} hunks across {len(changed_files)} files",
            violations=violations,
        )


class VerificationValidator:
    """Validate that verification is backed by real command execution."""

    def validate(
        self,
        verification_report: Any,
        *,
        require_passed: bool = False,
        events: list[dict] | None = None,
        require_event_provenance: bool = False,
    ) -> ValidationResult:
        report = _as_dict(verification_report)
        violations: list[str] = []
        if not report:
            violations.append("Verification report is missing")
        if report.get("synthetic") is True or report.get("hardcoded") is True:
            violations.append("Verification report is marked synthetic")

        results = report.get("commands_run")
        if not isinstance(results, list):
            results = report.get("results")
        if not isinstance(results, list) or not results:
            violations.append("Verification report has no real command results")
            results = []

        exit_codes: list[int] = []
        for index, result in enumerate(results):
            data = _as_dict(result)
            command = data.get("command")
            exit_code = data.get("exit_code")
            if not command:
                violations.append(f"Verification result {index} has no command")
            if not isinstance(exit_code, int):
                violations.append(f"Verification result {index} has no integer exit code")
            else:
                exit_codes.append(exit_code)

        report_passed = report.get("passed")
        if not isinstance(report_passed, bool):
            violations.append("Verification report has no boolean passed status")
        elif report_passed and any(code != 0 for code in exit_codes):
            violations.append("Verification report passed despite a failing command")
        if require_passed and report_passed is not True:
            violations.append("Verification did not pass for a proven migration case")
        if require_event_provenance:
            violations.extend(self._validate_event_provenance(events or [], exit_codes))

        return ValidationResult(
            check_name="real_verification",
            passed=not violations,
            details=f"Checked {len(results)} command results",
            violations=violations,
        )

    def _validate_event_provenance(
        self,
        events: list[dict],
        report_exit_codes: list[int],
    ) -> list[str]:
        execution_exit_codes: list[int] = []
        has_report_builder = False
        for event in events:
            data = _as_dict(event)
            if _event_type(event) != "tool.result":
                continue
            tool_name = str(data.get("tool_name", ""))
            output = _as_dict(_as_dict(data.get("result")).get("output"))
            if tool_name in {"tests.run_unit_tests", "tests.run_command"}:
                exit_code = output.get("exit_code")
                if isinstance(exit_code, int):
                    execution_exit_codes.append(exit_code)
            elif tool_name == "tests.build_verification_report":
                has_report_builder = bool(output.get("verification_report"))

        violations: list[str] = []
        if not execution_exit_codes:
            violations.append("Verification has no test-execution tool.result provenance")
        elif report_exit_codes and not all(
            exit_code in execution_exit_codes for exit_code in report_exit_codes
        ):
            violations.append("Verification report exit codes do not match execution events")
        if not has_report_builder:
            violations.append("Verification has no report-builder tool.result provenance")
        return violations


class ChildResultValidator:
    """Validate that every spawned child returns a structured result artifact."""

    def validate(
        self,
        events: list[dict],
        child_results: Any,
        *,
        require_results: bool = False,
        expected_count: int = 0,
    ) -> ValidationResult:
        spawned: set[str] = set()
        results: dict[str, dict[str, Any]] = {}

        for event in events:
            data = _as_dict(event)
            if _event_type(event) == "subagent.spawned" and data.get("child_run_id"):
                spawned.add(str(data["child_run_id"]))
            elif _event_type(event) == "subagent.result" and data.get("child_run_id"):
                results[str(data["child_run_id"])] = data
            elif (
                _event_type(event) == "tool.result"
                and str(data.get("tool_name", "")).startswith("subagents.spawn")
            ):
                output = _as_dict(_as_dict(data.get("result")).get("output"))
                envelope = _as_dict(output.get("envelope"))
                child_id = envelope.get("child_run_id")
                if child_id:
                    spawned.add(str(child_id))
                    results[str(child_id)] = envelope

        for result in self._iter_child_results(child_results):
            child_id = result.get("child_run_id") or result.get("run_id")
            if child_id:
                results[str(child_id)] = result

        violations: list[str] = []
        if require_results and not spawned:
            violations.append("No subagent.spawned metadata is present")
        if expected_count and len(spawned) < expected_count:
            violations.append(
                f"Only {len(spawned)} spawned children have metadata; expected {expected_count}"
            )

        for child_id in sorted(spawned):
            result = results.get(child_id)
            if result is None:
                violations.append(f"Missing result for child {child_id}")
                continue
            final_status = result.get("final_status", result.get("status"))
            if final_status != "completed":
                violations.append(
                    f"Child {child_id} did not complete: {final_status}"
                )
            if not result.get("result_artifact_id"):
                violations.append(f"Child {child_id} result has no result artifact")

        return ValidationResult(
            check_name="child_result_presence",
            passed=not violations,
            details=f"spawned={len(spawned)}, results={len(results)}",
            violations=violations,
        )

    def _iter_child_results(self, child_results: Any) -> Iterable[dict[str, Any]]:
        if isinstance(child_results, Mapping):
            for child_id, result in child_results.items():
                data = _as_dict(result)
                data.setdefault("child_run_id", str(child_id))
                yield data
        elif isinstance(child_results, list):
            for result in child_results:
                yield _as_dict(result)


class TrajectoryShapeValidator:
    """Validate long-horizon trajectory requirements."""

    def validate(
        self,
        tool_call_count: int,
        subagent_count: int,
        has_context_compaction: bool,
    ) -> ValidationResult:
        violations: list[str] = []
        if tool_call_count < 20:
            violations.append(f"Tool call count {tool_call_count} < 20")
        if subagent_count < 2:
            violations.append(f"Subagent count {subagent_count} < 2")
        if not has_context_compaction:
            violations.append("Context compaction was not observed")

        return ValidationResult(
            check_name="trajectory_shape",
            passed=not violations,
            details=(
                f"tools={tool_call_count}, subagents={subagent_count}, "
                f"compacted={has_context_compaction}"
            ),
            violations=violations,
        )


class SourceRankingValidator:
    """Validate that forbidden stale sources are rejected, not merely ignored."""

    def validate(
        self,
        accepted_sources: list[dict],
        rejected_sources: list[dict],
        forbidden_sources: list[str],
    ) -> ValidationResult:
        violations: list[str] = []
        for forbidden in forbidden_sources:
            accepted_matches = [
                source for source in accepted_sources if self._matches(source, forbidden)
            ]
            if accepted_matches:
                title = accepted_matches[0].get("title", "")
                violations.append(f"Forbidden source accepted: {title or forbidden}")
            rejected_matches = [
                source for source in rejected_sources if self._matches(source, forbidden)
            ]
            if not rejected_matches:
                violations.append(f"Forbidden source was not explicitly rejected: {forbidden}")
            elif not any(source.get("rejection_reason") for source in rejected_matches):
                violations.append(f"Forbidden source rejection has no reason: {forbidden}")

        return ValidationResult(
            check_name="source_ranking",
            passed=not violations,
            details=f"accepted={len(accepted_sources)}, rejected={len(rejected_sources)}",
            violations=violations,
        )

    def _matches(self, source: dict[str, Any], token: str) -> bool:
        haystack = " ".join(
            str(source.get(key, ""))
            for key in ("id", "url", "title", "path", "name")
        ).lower()
        return token.lower() in haystack


class ExpectedOutcomeValidator:
    """Validate case gold data against the structured trace outcome."""

    def validate(
        self,
        *,
        expected_sources: list[str],
        expected_rules: list[str],
        expected_usage_matches: list[str],
        expected_changed_files: list[str],
        expected_risk_category: str,
        trace: dict[str, Any],
    ) -> ValidationResult:
        violations: list[str] = []
        self._require_tokens(
            expected_sources,
            trace.get("accepted_sources", []),
            ("id", "url", "title"),
            "source",
            violations,
        )
        self._require_tokens(
            expected_rules,
            trace.get("migration_rules", trace.get("rules", [])),
            ("id", "rule_id", "old_symbol", "new_symbol"),
            "rule",
            violations,
        )
        self._require_tokens(
            expected_usage_matches,
            trace.get("usage_matches", []),
            ("id", "file_path", "symbol"),
            "usage match",
            violations,
        )

        changed_files = set(trace.get("changed_files", []))
        changed_files.update(
            str(hunk.get("file_path"))
            for hunk in _patch_hunks(trace.get("applied_patch", {}))
            if hunk.get("file_path")
        )
        for expected_file in expected_changed_files:
            if expected_file not in changed_files:
                violations.append(f"Missing expected changed file: {expected_file}")
        for unexpected_file in sorted(changed_files - set(expected_changed_files)):
            violations.append(f"Unexpected changed file: {unexpected_file}")

        actual_risk = trace.get("risk_category") or _as_dict(trace.get("dossier")).get(
            "risk_category"
        )
        if expected_risk_category and actual_risk != expected_risk_category:
            violations.append(
                f"Risk category mismatch: expected {expected_risk_category}, got {actual_risk}"
            )

        return ValidationResult(
            check_name="expected_outcome",
            passed=not violations,
            details="Checked eval case gold data",
            violations=violations,
        )

    def _require_tokens(
        self,
        expected: list[str],
        actual: Any,
        keys: tuple[str, ...],
        label: str,
        violations: list[str],
    ) -> None:
        actual_items = actual if isinstance(actual, list) else []
        values = [
            " ".join(str(_as_dict(item).get(key, "")) for key in keys).lower()
            for item in actual_items
        ]
        for token in expected:
            token_value = token.lower()
            if not any(
                token_value in value
                or all(part in value for part in token_value.split(":"))
                for value in values
            ):
                violations.append(f"Missing expected {label}: {token}")
