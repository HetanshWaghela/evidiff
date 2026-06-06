#!/usr/bin/env python3
"""Pydantic v1 -> v2 migration demo using live Groq model.

This script runs the full Evidiff pipeline for pydantic method-rename migration
using GroqModelClient (requires GROQ_API_KEY and --allow-network).

Usage:
    GROQ_API_KEY=<key> python scripts/demo_pydantic_migration.py [--fake]

The --fake flag uses FakeModelClient with the deterministic pydantic script,
allowing a no-network dry-run of the pipeline.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from evidiff.config import load_config
from evidiff.runtime.agent import AgentRuntime, RunBudget
from evidiff.runtime.context import ContextManager
from evidiff.runtime.events import EventType
from evidiff.runtime.model_client import FakeModelClient
from evidiff.runtime.registry import ToolRegistry
from evidiff.runtime.subagents import SubagentManager
from evidiff.demo.scripted_runs import pydantic_v2_migration_script
from evidiff.tools.catalog import build_tool_catalog


def build_registry(subagent_manager: SubagentManager) -> ToolRegistry:
    reg = ToolRegistry()
    for spec in build_tool_catalog(subagent_manager=subagent_manager):
        reg.register(spec)
    return reg


async def run_demo(*, use_fake: bool = False) -> dict:
    print("=" * 60)
    print("Evidiff Demo: pydantic v1 -> v2 Migration")
    print("=" * 60)

    artifact_root = Path("artifacts/runs/demo_pydantic")
    if artifact_root.exists():
        shutil.rmtree(artifact_root)
    artifact_root.mkdir(parents=True, exist_ok=True)

    config = load_config(allow_network=not use_fake, artifact_root=str(artifact_root))

    if use_fake:
        decisions = pydantic_v2_migration_script(artifact_root=str(artifact_root))
        model_client = FakeModelClient(decisions)
        child_decision_factory = None
        print(f"\nMode: fake (deterministic, {len(decisions)} steps)")
    else:
        from evidiff.runtime.errors import MissingCredentials
        try:
            model_client = config.build_groq_client()
        except MissingCredentials as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            sys.exit(1)
        child_decision_factory = None
        print("\nMode: live Groq (autonomous agent)")

    subagent_manager = SubagentManager(
        model_client=model_client,
        parent_run_id="pydantic_demo_parent",
        artifact_root=artifact_root,
        child_decision_factory=child_decision_factory,
    )

    registry = build_registry(subagent_manager)
    print(f"Registry: {registry.tool_count()} tools, {registry.namespace_count()} namespaces")

    context_manager = ContextManager(artifact_root=artifact_root)
    budget = RunBudget(max_steps=60, remaining_steps=60)
    runtime = AgentRuntime(
        model_client=model_client,
        registry=registry,
        goal="Migrate pydantic from v1 API to v2 method names",
        budget=budget,
        context_manager=context_manager,
    )

    print("\nRunning migration...")
    state = await runtime.run()

    errors = [e for e in runtime.events if e.event_type == EventType.TOOL_ERROR]
    if errors:
        print(f"\nERRORS DETECTED ({len(errors)}):")
        for e in errors:
            print(f"  - {e.tool_name}: {e.error_message}")
        sys.exit(1)

    if not state.terminal_result or state.terminal_result.status != "completed":
        raise RuntimeError(
            f"Demo ended without completion: "
            f"{state.terminal_result.status if state.terminal_result else 'unknown'}"
        )

    print("\n" + "=" * 60)
    print("Demo Complete")
    print("=" * 60)
    print(f"Run ID:        {state.run_id}")
    print(f"Tool calls:    {state.tool_call_count}")
    print(f"Subagent runs: {state.subagent_count}")
    print(f"Final status:  {state.terminal_result.status}")
    print(f"State sequence: {' -> '.join(state.state_sequence)}")

    events_file = artifact_root / "events.jsonl"
    with events_file.open("w") as f:
        for event in runtime.events:
            f.write(event.model_dump_json() + "\n")
    print(f"\nEvents written to: {events_file}")

    golden_trace = {
        "run_id": state.run_id,
        "state_sequence": state.state_sequence,
        "tool_call_count": state.tool_call_count,
        "subagent_count": state.subagent_count,
        "final_status": state.terminal_result.status,
        "artifact_root": str(artifact_root),
    }
    trace_file = artifact_root / "golden_trace.json"
    trace_file.write_text(json.dumps(golden_trace, indent=2, default=str))
    print(f"Golden trace written to: {trace_file}")

    # Close Groq client if live
    from evidiff.runtime.model_client import GroqModelClient
    if isinstance(model_client, GroqModelClient):
        await model_client.close()

    return golden_trace


if __name__ == "__main__":
    use_fake = "--fake" in sys.argv
    result = asyncio.run(run_demo(use_fake=use_fake))
    print(f"\nFinal: {result['tool_call_count']} tool calls, status={result['final_status']}")
