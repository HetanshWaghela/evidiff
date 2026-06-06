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
            "supported_tool_count": sum(spec.supported for spec in catalog),
            "support_tiers": {
                tier: sum(spec.support_tier == tier for spec in catalog)
                for tier in ("A", "B", "C")
            },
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


_TARGET_DEFAULTS = {
    "paymentsdk": {
        "repo": "tests/fixtures/shop_app",
        "upgrade": "paymentsdk:1.4.0->2.0.0",
        "research_corpus": "tests/fixtures/upstream/paymentsdk_v2",
        "artifact_root": "artifacts/runs/cli_run_paymentsdk",
    },
    "pydantic": {
        "repo": "tests/fixtures/pydantic_v1_app",
        "upgrade": "pydantic:>=1.10.0,<2.0.0->>=2.0.0",
        "research_corpus": "tests/fixtures/upstream/pydantic_v2",
        "artifact_root": "artifacts/runs/cli_run_pydantic",
    },
}


@main.command()
@click.option(
    "--target",
    type=click.Choice(["paymentsdk", "pydantic"]),
    default="paymentsdk",
    help="Migration target (selects default fixture paths and goal)",
)
@click.option("--repo", default=None, help="Repository root (overrides target default)")
@click.option("--upgrade", default=None, help="Requested dependency upgrade (overrides target default)")
@click.option(
    "--research-corpus",
    default=None,
    help="Fixture corpus used when network access is disabled (overrides target default)",
)
@click.option("--artifact-root", default=None, help="Run artifact directory (overrides target default)")
@click.option("--allow-network", is_flag=True, help="Allow network-capable tools")
@click.option(
    "--fake-model/--live-groq",
    default=True,
    help="Use the deterministic model script or a live model provider",
)
@click.option(
    "--provider",
    type=click.Choice(["opencode", "groq"]),
    default="opencode",
    help="Live model provider (opencode Zen / DeepSeek by default; or Groq)",
)
@click.option(
    "--live-subagents/--scripted-subagents",
    default=False,
    help="In live mode, run child agents model-driven too (default: scripted children)",
)
def run(
    target: str,
    repo: str | None,
    upgrade: str | None,
    research_corpus: str | None,
    artifact_root: str | None,
    allow_network: bool,
    fake_model: bool,
    provider: str,
    live_subagents: bool,
) -> None:
    """Run an evidence-backed migration."""
    from evidiff.config import load_config
    from evidiff.runtime.errors import MissingCredentials
    from evidiff.demo.scripted_runs import (
        paymentsdk_v2_migration_script,
        pydantic_v2_migration_script,
        subagent_child_script,
    )
    from evidiff.runtime.agent import AgentRuntime, RunBudget
    from evidiff.runtime.context import ContextManager
    from evidiff.runtime.events import EventType
    from evidiff.runtime.executor import Executor, ExecutorConfig
    from evidiff.runtime.model_client import FakeModelClient
    from evidiff.runtime.policy import PolicyConfig
    from evidiff.runtime.registry import ToolRegistry
    from evidiff.runtime.subagents import SubagentManager
    from evidiff.tools.catalog import build_tool_catalog

    # Apply target defaults then allow explicit overrides
    defaults = _TARGET_DEFAULTS[target]
    repo = repo or defaults["repo"]
    upgrade = upgrade or defaults["upgrade"]
    research_corpus = research_corpus or defaults["research_corpus"]
    artifact_root = artifact_root or defaults["artifact_root"]

    async def _run() -> dict:
        repo_path = Path(repo).resolve()
        corpus_path = Path(research_corpus).resolve()
        run_artifact_root = Path(artifact_root).resolve()
        if not repo_path.is_dir():
            raise click.ClickException(f"Repository does not exist: {repo}")
        if fake_model and not corpus_path.is_dir():
            raise click.ClickException(f"Research corpus does not exist: {research_corpus}")
        run_artifact_root.mkdir(parents=True, exist_ok=True)

        config = load_config(
            allow_network=allow_network,
            artifact_root=str(run_artifact_root),
        )

        if fake_model:
            if target == "pydantic":
                script = pydantic_v2_migration_script(
                    source_repo=str(repo_path),
                    corpus_dir=str(corpus_path),
                    artifact_root=str(run_artifact_root),
                )
            else:
                script = paymentsdk_v2_migration_script(
                    source_repo=str(repo_path),
                    corpus_dir=str(corpus_path),
                    artifact_root=str(run_artifact_root),
                )
            model_client = FakeModelClient(script)

            def child_factory(agent_name: str, task: str):
                return subagent_child_script(
                    agent_name,
                    task,
                    corpus_dir=str(corpus_path),
                    workspace=str(run_artifact_root / "workspace" / "repo"),
                )
        else:
            if not config.allow_network:
                raise click.ClickException(
                    "Live model runs require explicit network permission. Pass --allow-network."
                )
            try:
                if provider == "opencode":
                    model_client = config.build_opencode_client()
                else:
                    model_client = config.build_groq_client()
            except MissingCredentials as e:
                raise click.ClickException(str(e))

            if live_subagents:
                # Fully autonomous: child agents are also model-driven.
                child_factory = None
            else:
                # Controlled live run: the PARENT is live/model-driven, but child
                # agents run their known-good deterministic scripts. This keeps a
                # bounded, reliable run (live children can wander or stall on
                # weaker models) while still proving live parent autonomy.
                def child_factory(agent_name: str, task: str):
                    return subagent_child_script(
                        agent_name,
                        task,
                        corpus_dir=str(corpus_path),
                        workspace=str(run_artifact_root / "workspace" / "repo"),
                    )

        subagent_manager = SubagentManager(
            model_client=model_client,
            parent_run_id="cli_parent",
            artifact_root=run_artifact_root,
            child_decision_factory=child_factory,
        )

        registry = ToolRegistry()
        for spec in build_tool_catalog(subagent_manager=subagent_manager):
            registry.register(spec)

        executor = Executor(
            registry,
            ExecutorConfig(
                policy=PolicyConfig(
                    allow_network=config.allow_network,
                    repo_root=str(config.repo_root),
                    artifact_root=str(run_artifact_root),
                )
            ),
        )
        budget = RunBudget(max_steps=50, remaining_steps=50)

        # Stream the JSONL ledger to disk as events are emitted so progress is
        # observable live and a run killed mid-flight still leaves its ledger.
        events_file = run_artifact_root / "events.jsonl"
        events_fh = events_file.open("w")

        def _event_sink(event) -> None:
            events_fh.write(event.model_dump_json() + "\n")
            events_fh.flush()

        runtime = AgentRuntime(
            model_client=model_client,
            registry=registry,
            goal=(
                f"Migrate {upgrade} in {repo_path}. "
                f"Upstream migration sources (corpus_dir for research.extract_source_cards) "
                f"are at {corpus_path}."
            ),
            budget=budget,
            executor=executor,
            context_manager=ContextManager(run_artifact_root),
            event_sink=_event_sink,
        )

        try:
            state = await runtime.run()
        finally:
            from evidiff.runtime.model_client import GroqModelClient

            if isinstance(model_client, GroqModelClient):
                await model_client.close()
            events_fh.close()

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
    if result["status"] != "completed":
        raise click.ClickException(
            f"Run ended without successful completion: {result['status']}"
        )


def _changed_files_from_events(events_file: Path) -> list[str]:
    """Extract the repo-relative files the migration changed, from the event log.

    Prefers migration.apply_recipe's files_changed; falls back to the patch_hunk
    file paths in the built evidence graph.
    """
    if not events_file.is_file():
        return []
    changed: list[str] = []
    graph_files: list[str] = []
    for line in events_file.read_text().splitlines():
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("event_type") != "tool.result":
            continue
        out = (e.get("result") or {}).get("output") or {}
        if e.get("tool_name") == "migration.apply_recipe":
            for f in out.get("files_changed", []) or []:
                if f not in changed:
                    changed.append(f)
        if e.get("tool_name") == "report.build_evidence_graph":
            graph = out.get("evidence_graph") or out
            for n in (graph.get("nodes") or []):
                if n.get("kind") == "patch_hunk":
                    fp = (n.get("data") or {}).get("file_path")
                    if fp and fp not in graph_files:
                        graph_files.append(fp)
    return changed or graph_files


@main.command()
@click.argument("run_dir")
@click.option("--repo", "repo", required=True, help="Target GitHub repository OWNER/REPO")
@click.option("--base", default="main", help="Base branch for the PR")
@click.option("--branch", default=None, help="Head branch name (default: evidiff/<run_id>)")
@click.option("--title", default=None, help="PR title (default: derived from the dossier)")
@click.option("--allow-unproven", is_flag=True, help="Publish even if the run is not proven (fail-open)")
@click.option("--dry-run", is_flag=True, help="Print every step without cloning, pushing, or opening a PR")
def publish(run_dir: str, repo: str, base: str, branch: str | None,
            title: str | None, allow_unproven: bool, dry_run: bool) -> None:
    """Open a real GitHub pull request from a PROVEN migration run.

    Takes a completed run directory (its proven workspace + dossier), clones the
    target repo, applies the migrated files on a fresh branch, pushes, and opens a
    PR whose body is the evidence dossier. Refuses to publish an unproven run
    unless --allow-unproven is given (fail-closed).
    """
    import tempfile

    from evidiff.tools.github import (
        BranchInput, CloneRepoInput, CommitPushInput, OpenPullRequestInput,
        StageFilesInput, clone_repo, commit_push, create_branch, open_pull_request,
        stage_files,
    )

    run = Path(run_dir).resolve()
    dossier = run / "migration_dossier.md"
    workspace = run / "workspace" / "repo"
    events_file = run / "events.jsonl"

    if not dossier.is_file():
        raise click.ClickException(f"No dossier at {dossier} — is this a completed run?")
    if not workspace.is_dir():
        raise click.ClickException(f"No workspace at {workspace} — is this a completed run?")

    dossier_text = dossier.read_text()
    proven = "Risk Category: `proven`" in dossier_text
    if not proven and not allow_unproven:
        raise click.ClickException(
            "Refusing to publish: this run is not proven. Re-run the migration to a "
            "proven dossier, or pass --allow-unproven to override (not recommended)."
        )

    changed = _changed_files_from_events(events_file)
    if not changed:
        raise click.ClickException("Could not determine changed files from the run's event log.")

    branch = branch or f"evidiff/{run.name}"
    title = title or f"Evidiff: evidence-backed migration ({run.name})"
    message = title

    async def _publish() -> dict:
        steps: list[dict] = []

        def check(out, label):
            steps.append({"step": label, "ok": out.ok, "detail": out.detail,
                          "stderr": out.stderr[:300]})
            if not out.ok:
                raise click.ClickException(f"{label} failed: {out.stderr.strip()[:400]}")
            return out

        with tempfile.TemporaryDirectory(prefix="evidiff_publish_") as tmp:
            clone_dir = str(Path(tmp) / "clone")
            check(await clone_repo(CloneRepoInput(repo=repo, ref=base, dest=clone_dir, dry_run=dry_run)), "clone")
            check(await create_branch(BranchInput(repo_root=clone_dir, branch=branch, dry_run=dry_run)), "branch")
            check(await stage_files(StageFilesInput(repo_root=clone_dir, source_root=str(workspace),
                                                    files=changed, dry_run=dry_run)), "stage")
            check(await commit_push(CommitPushInput(repo_root=clone_dir, branch=branch,
                                                    message=message, dry_run=dry_run)), "commit_push")
            pr = check(await open_pull_request(OpenPullRequestInput(
                repo=repo, base=base, head=branch, title=title,
                body_file=str(dossier), dry_run=dry_run)), "open_pr")
            return {"proven": proven, "changed_files": changed, "branch": branch,
                    "pr_url": pr.url, "dry_run": dry_run, "steps": steps}

    result = asyncio.run(_publish())
    click.echo(json.dumps(result, indent=2))
    if result.get("pr_url"):
        click.echo(f"\nOpened PR: {result['pr_url']}")
    elif dry_run:
        click.echo("\n[dry-run] no PR opened.")


@main.command()
@click.option("--cases", default="evals/cases.yaml", help="Eval cases YAML path")
def eval(cases: str) -> None:
    """Run evaluation harness."""
    from evidiff.evaluators.cases import load_cases
    from evidiff.evaluators.runner import EvalRunner, write_report_json, write_report_markdown
    from evidiff.runtime.registry import ToolRegistry

    case_set = load_cases(cases)
    runner = EvalRunner(ToolRegistry())

    async def _run_bad_source_trap() -> dict:
        from evidiff.runtime.agent import AgentRuntime, RunBudget
        from evidiff.runtime.model_client import AgentDecision, FakeModelClient, FinalResult
        from evidiff.runtime.registry import ToolRegistry
        from evidiff.tools.catalog import build_tool_catalog

        decisions = [
            AgentDecision(tool_name="repo.prepare_workspace", arguments={
                "source_repo": "tests/fixtures/shop_app",
                "workspace_root": "artifacts/runs/eval_bad_source/workspace/repo",
            }),
            AgentDecision(tool_name="dependency.read_manifest", arguments={
                "repo_root": {"$from_tool": "repo.prepare_workspace", "path": "output.workspace_root"},
                "manifest_name": "requirements.txt",
            }),
            AgentDecision(tool_name="dependency.locate_dependency", arguments={
                "repo_root": {"$from_tool": "repo.prepare_workspace", "path": "output.workspace_root"},
                "dep_name": "paymentsdk",
            }),
            AgentDecision(tool_name="research.extract_source_cards", arguments={
                "corpus_dir": "tests/fixtures/upstream/paymentsdk_v2",
            }),
            AgentDecision(tool_name="research.rank_sources", arguments={
                "source_cards": {
                    "$from_tool": "research.extract_source_cards",
                    "path": "output.source_cards",
                },
                "authority_threshold": 0.75,
            }),
            AgentDecision(final=FinalResult(
                summary="Rejected contradictory stale source; no patch attempted",
                status="completed",
            )),
        ]
        registry = ToolRegistry()
        for spec in build_tool_catalog():
            registry.register(spec)
        runtime = AgentRuntime(
            model_client=FakeModelClient(decisions),
            registry=registry,
            goal="Evaluate contradictory paymentsdk sources without patching",
            budget=RunBudget(max_steps=10, remaining_steps=10),
        )
        state = await runtime.run()
        return {
            "run_id": state.run_id,
            "tool_calls": [
                event.tool_name
                for event in runtime.events
                if getattr(event.event_type, "value", event.event_type) == "tool.call"
            ],
            "state_sequence": state.state_sequence,
            "tool_call_count": state.tool_call_count,
            "subagent_count": state.subagent_count,
            "has_context_compaction": False,
            "events": [event.model_dump() for event in runtime.events],
            "risk_category": "unproven",
            "dossier": {"risk_category": "unproven"},
        }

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

    bad_source_trace = asyncio.run(_run_bad_source_trap())
    traces = {}
    for case in case_set.cases:
        case_trace = dict(trace)
        if case.id == "bad_source_trap":
            case_trace = bad_source_trace
        traces[case.id] = case_trace
    report = runner.run_cases(cases, traces)

    # Write reports
    write_report_json(report, "eval_report.json")
    write_report_markdown(report, "eval_report.md")

    click.echo(f"Eval complete: {report.passed_count}/{report.passed_count + report.failed_count} passed")
    click.echo("Reports written to eval_report.json and eval_report.md")
    if report.failed_count:
        raise click.ClickException(f"{report.failed_count} evaluation case(s) failed")


@main.group()
def smoke() -> None:
    """Run live smoke tests (requires EVIDIFF_LIVE_GROQ=1)."""


@smoke.command()
@click.option("--allow-network", is_flag=True, help="Allow network access")
def groq(allow_network: bool) -> None:
    """Run bounded live Groq smoke: tool selection + structured output."""
    import asyncio
    import json

    from evidiff.smoke import SmokeBudget, run_groq_smoke
    from evidiff.runtime.errors import MissingCredentials

    async def _run():
        try:
            return await run_groq_smoke(
                budget=SmokeBudget(),
                allow_network=allow_network,
            )
        except MissingCredentials as e:
            raise click.ClickException(str(e))

    result = asyncio.run(_run())
    output = result.to_dict()
    click.echo(json.dumps(output, indent=2))

    if not result.ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
