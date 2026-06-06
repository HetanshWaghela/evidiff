"""Tests for the github publishing tools and the publish event-parsing helper.

All network/side-effecting paths use dry_run, so these run offline and never
touch git, gh, or a real repository.
"""

from __future__ import annotations

import asyncio
import json

from evidiff.cli import _changed_files_from_events
from evidiff.tools.catalog import build_tool_catalog
from evidiff.tools.github import (
    BranchInput,
    CloneRepoInput,
    CommandOutput,
    CommitPushInput,
    OpenPullRequestInput,
    StageFilesInput,
    clone_repo,
    commit_push,
    create_branch,
    github_tools,
    open_pull_request,
    stage_files,
)


def test_github_tools_registered_in_catalog() -> None:
    names = {s.name for s in build_tool_catalog()}
    for t in github_tools:
        assert t.name in names
    assert "github.open_pull_request" in names


def test_clone_repo_dry_run_builds_gh_command() -> None:
    out = asyncio.run(clone_repo(CloneRepoInput(repo="me/app", ref="main", dest="/tmp/x", dry_run=True)))
    assert isinstance(out, CommandOutput) and out.ok
    assert "gh repo clone me/app /tmp/x" in out.detail


def test_create_branch_and_commit_push_dry_run() -> None:
    b = asyncio.run(create_branch(BranchInput(repo_root="/tmp/x", branch="evidiff/run1", dry_run=True)))
    assert b.ok and "checkout -b evidiff/run1" in b.detail
    c = asyncio.run(commit_push(CommitPushInput(repo_root="/tmp/x", branch="evidiff/run1", message="m", dry_run=True)))
    assert c.ok and "git commit" in c.detail


def test_open_pull_request_dry_run() -> None:
    out = asyncio.run(open_pull_request(OpenPullRequestInput(
        repo="me/app", base="main", head="evidiff/run1", title="t", body_file="/tmp/d.md", dry_run=True)))
    assert out.ok and "gh pr create --repo me/app" in out.detail


def test_stage_files_missing_source_fails(tmp_path) -> None:
    out = asyncio.run(stage_files(StageFilesInput(
        repo_root=str(tmp_path), source_root=str(tmp_path), files=["nope.py"], dry_run=True)))
    assert not out.ok and "missing migrated file" in out.stderr


def test_changed_files_prefers_apply_recipe(tmp_path) -> None:
    ev = tmp_path / "events.jsonl"
    lines = [
        {"event_type": "tool.result", "tool_name": "migration.apply_recipe",
         "result": {"output": {"files_changed": ["models.py"]}}},
        {"event_type": "tool.result", "tool_name": "report.build_evidence_graph",
         "result": {"output": {"evidence_graph": {"nodes": [
             {"kind": "patch_hunk", "data": {"file_path": "other.py"}}]}}}},
    ]
    ev.write_text("\n".join(json.dumps(x) for x in lines))
    assert _changed_files_from_events(ev) == ["models.py"]


def test_changed_files_falls_back_to_graph(tmp_path) -> None:
    ev = tmp_path / "events.jsonl"
    lines = [
        {"event_type": "tool.result", "tool_name": "report.build_evidence_graph",
         "result": {"output": {"evidence_graph": {"nodes": [
             {"kind": "patch_hunk", "data": {"file_path": "models.py"}},
             {"kind": "rule", "data": {}}]}}}},
    ]
    ev.write_text("\n".join(json.dumps(x) for x in lines))
    assert _changed_files_from_events(ev) == ["models.py"]
