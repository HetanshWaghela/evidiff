"""Evidiff CLI."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import click


@click.group()
@click.version_option(package_name="evidiff")
def main() -> None:
    """Evidiff: evidence-backed dependency/API migration agent."""


@main.command()
@click.option("--json", "as_json", is_flag=True, help="Output as JSON")
def tools(as_json: bool) -> None:
    """Show registered tools."""
    from evidiff.tools.catalog import build_tool_catalog

    catalog = build_tool_catalog()
    namespaces: dict[str, list[str]] = {}
    for spec in catalog:
        namespaces.setdefault(spec.namespace, []).append(spec.name)

    if as_json:
        data = {
            "tool_count": len(catalog),
            "namespace_count": len(namespaces),
            "namespaces": {ns: sorted(tools) for ns, tools in sorted(namespaces.items())},
        }
        click.echo(json.dumps(data, indent=2))
    else:
        click.echo(f"Tools: {len(catalog)}")
        click.echo(f"Namespaces: {len(namespaces)}")
        for ns in sorted(namespaces):
            click.echo(f"  {ns}: {len(namespaces[ns])} tools")
            for name in sorted(namespaces[ns]):
                click.echo(f"    - {name}")


@main.command()
@click.option("--repo", default="tests/fixtures/shop_app", help="Repository root")
@click.option("--fake-model", is_flag=True, help="Use deterministic FakeModelClient")
def run(repo: str, fake_model: bool) -> None:
    """Run an evidence-backed migration."""
    from evidiff.demo.scripted_runs import paymentsdk_v2_migration_script, subagent_child_script
    from evidiff.runtime.agent import AgentRuntime, RunBudget
    from evidiff.runtime.events import EventType
    from evidiff.runtime.model_client import FakeModelClient
    from evidiff.runtime.registry import ToolRegistry
    from evidiff.runtime.subagents import SubagentManager
    from evidiff.tools.catalog import build_tool_catalog

    async def _run() -> dict:
        artifact_root = Path("artifacts/runs/cli_run")
        artifact_root.mkdir(parents=True, exist_ok=True)

        subagent_manager = SubagentManager(
            model_client=FakeModelClient(),
            parent_run_id="cli_parent",
            artifact_root=artifact_root,
            child_decision_factory=subagent_child_script,
        )

        decisions = paymentsdk_v2_migration_script()
        model_client = FakeModelClient(decisions)

        registry = ToolRegistry()
        for spec in build_tool_catalog(subagent_manager=subagent_manager):
            registry.register(spec)

        budget = RunBudget(max_steps=50, remaining_steps=50)
        runtime = AgentRuntime(
            model_client=model_client,
            registry=registry,
            goal=f"Migrate dependencies in {repo}",
            budget=budget,
        )

        state = await runtime.run()

        # Write events
        events_file = artifact_root / "events.jsonl"
        with events_file.open("w") as f:
            for event in runtime.events:
                f.write(event.model_dump_json() + "\n")

        # Check for errors
        errors = [e for e in runtime.events if e.event_type == EventType.TOOL_ERROR]
        if errors:
            click.echo(f"ERRORS: {len(errors)}", err=True)
            for e in errors:
                click.echo(f"  - {e.tool_name}: {e.error_message}", err=True)
            sys.exit(1)

        return {
            "run_id": state.run_id,
            "tool_calls": state.tool_call_count,
            "subagent_count": state.subagent_count,
            "status": state.terminal_result.status if state.terminal_result else "unknown",
            "events_file": str(events_file),
        }

    result = asyncio.run(_run())
    click.echo(json.dumps(result, indent=2))


@main.command()
@click.option("--cases", default="evals/cases.yaml", help="Eval cases YAML path")
def eval(cases: str) -> None:
    """Run evaluation harness."""
    from evidiff.evaluators.cases import load_cases
    from evidiff.evaluators.runner import EvalRunner, write_report_json, write_report_markdown
    from evidiff.runtime.registry import ToolRegistry

    case_set = load_cases(cases)
    runner = EvalRunner(ToolRegistry())

    # Load golden trace if available
    trace_file = Path("artifacts/runs/demo_paymentsdk/golden_trace.json")
    if trace_file.exists():
        trace = json.loads(trace_file.read_text())
    else:
        trace = {
            "tool_calls": [],
            "state_sequence": ["init"],
            "tool_call_count": 0,
            "subagent_count": 0,
            "has_context_compaction": False,
            "accepted_sources": [],
            "rejected_sources": [],
            "dossier": {},
            "available_artifacts": [],
            "events": [],
        }

    traces = {case.id: trace for case in case_set.cases}
    report = runner.run_cases(cases, traces)

    # Write reports
    write_report_json(report, "eval_report.json")
    write_report_markdown(report, "eval_report.md")

    click.echo(f"Eval complete: {report.passed_count}/{report.passed_count + report.failed_count} passed")
    click.echo("Reports written to eval_report.json and eval_report.md")


if __name__ == "__main__":
    main()
