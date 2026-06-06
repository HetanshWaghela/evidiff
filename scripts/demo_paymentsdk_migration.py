#!/usr/bin/env python3
"""Deterministic paymentsdk v1 -> v2 migration demo.

This script runs the full Evidiff demo using FakeModelClient.
It exercises 20+ parent-visible tool calls, at least two subagent runs,
and produces a migration dossier.

Usage:
    python scripts/demo_paymentsdk_migration.py
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from evidiff.runtime.agent import AgentRuntime, RunBudget
from evidiff.runtime.context import ContextManager
from evidiff.runtime.events import EventType
from evidiff.runtime.model_client import FakeModelClient
from evidiff.runtime.registry import ToolRegistry
from evidiff.runtime.subagents import SubagentManager
from evidiff.demo.scripted_runs import paymentsdk_v2_migration_script, subagent_child_script
from evidiff.tools.catalog import build_tool_catalog


def build_demo_registry(subagent_manager: SubagentManager) -> ToolRegistry:
    """Build registry with all available tools including real subagents."""
    reg = ToolRegistry()
    catalog = build_tool_catalog(subagent_manager=subagent_manager)
    for spec in catalog:
        reg.register(spec)
    return reg


async def run_demo() -> dict:
    """Run the paymentsdk migration demo."""
    print("=" * 60)
    print("Evidiff Demo: paymentsdk v1.4.0 -> v2.0.0 Migration")
    print("=" * 60)

    # Setup
    artifact_root = Path("artifacts/runs/demo_paymentsdk")
    if artifact_root.exists():
        shutil.rmtree(artifact_root)
    artifact_root.mkdir(parents=True, exist_ok=True)

    # Create SubagentManager
    subagent_manager = SubagentManager(
        model_client=FakeModelClient(),
        parent_run_id="demo_parent",
        artifact_root=artifact_root,
        child_decision_factory=subagent_child_script,
    )

    # Build scripted decisions
    decisions = paymentsdk_v2_migration_script()
    print(f"\nScripted decisions: {len(decisions)} steps")

    # Create FakeModelClient with decisions
    model_client = FakeModelClient(decisions)

    # Build registry with real subagent tools
    registry = build_demo_registry(subagent_manager)
    print(f"Registry: {registry.tool_count()} tools, {registry.namespace_count()} namespaces")

    # Create context manager
    context_manager = ContextManager(artifact_root=artifact_root)

    # Create runtime
    budget = RunBudget(max_steps=50, remaining_steps=50)
    runtime = AgentRuntime(
        model_client=model_client,
        registry=registry,
        goal="Migrate paymentsdk from v1.4.0 to v2.0.0",
        budget=budget,
        context_manager=context_manager,
    )

    # Run
    print("\nRunning migration...")
    state = await runtime.run()

    # Compact context if needed
    if context_manager._compaction_count == 0 and context_manager.should_compact(runtime.events):
        compaction_event = context_manager.compact(runtime.events, state.run_id)
        print(f"\nContext compacted: {compaction_event.events_compacted} events")

    # Check for errors
    errors = [e for e in runtime.events if e.event_type == EventType.TOOL_ERROR]
    if errors:
        print(f"\nERRORS DETECTED ({len(errors)}):")
        for e in errors:
            print(f"  - {e.tool_name}: {e.error_message}")
        sys.exit(1)
    if not state.terminal_result or state.terminal_result.status != "completed":
        raise RuntimeError(
            "Demo ended without successful completion: "
            f"{state.terminal_result.status if state.terminal_result else 'unknown'}"
        )

    # Summary
    print("\n" + "=" * 60)
    print("Demo Complete")
    print("=" * 60)
    print(f"Run ID: {state.run_id}")
    print(f"Tool calls: {state.tool_call_count}")
    print(f"Subagent runs: {state.subagent_count}")
    print(f"Final status: {state.terminal_result.status if state.terminal_result else 'unknown'}")
    print(f"State sequence: {' -> '.join(state.state_sequence)}")
    print(f"Events: {len(runtime.events)}")

    # Collect tool names from tool call events
    tool_names = []
    for event in runtime.events:
        if event.event_type == EventType.TOOL_CALL:
            tool_names.append(event.tool_name)
    print(f"Tools executed: {tool_names}")

    # Write events.jsonl
    events_file = artifact_root / "events.jsonl"
    with events_file.open("w") as f:
        for event in runtime.events:
            f.write(event.model_dump_json() + "\n")
    print(f"\nEvents written to: {events_file}")

    # Persist verification proof objects so every dossier artifact reference resolves.
    outputs = {}
    for event in runtime.events:
        if event.event_type == EventType.TOOL_RESULT:
            outputs[event.tool_name] = event.result.get("output", {})
    verification = outputs.get("tests.build_verification_report", {}).get(
        "verification_report", {}
    )
    if verification:
        subagent_manager.artifact_store.write_json(
            verification["id"],
            verification,
            artifact_type="verification_reports",
            writer_tool="tests.build_verification_report",
        )
        for result in verification.get("results", []):
            subagent_manager.artifact_store.write_json(
                result["id"],
                result,
                artifact_type="verification_results",
                writer_tool="tests.build_verification_report",
                parent_artifact_ids=[verification["id"]],
            )

    # Save golden trace with derived counts
    golden_trace = {
        "run_id": state.run_id,
        "state_sequence": state.state_sequence,
        "tool_calls": tool_names,
        "tool_call_count": state.tool_call_count,
        "subagent_count": state.subagent_count,
        "has_context_compaction": context_manager._compaction_count > 0,
        "final_status": state.terminal_result.status if state.terminal_result else "unknown",
        "artifact_root": str(artifact_root),
        "dossier_path": str(artifact_root / "migration_dossier.md"),
        "events": [e.model_dump() for e in runtime.events],
        "artifact_manifest": subagent_manager.artifact_store.get_manifest().model_dump(),
    }
    trace_file = artifact_root / "golden_trace.json"
    trace_file.write_text(json.dumps(golden_trace, indent=2, default=str))
    print(f"Golden trace written to: {trace_file}")

    return golden_trace


if __name__ == "__main__":
    result = asyncio.run(run_demo())
    print(f"\nFinal: {result['tool_call_count']} tool calls, status={result['final_status']}")
