"""GitHub publishing tools: clone, branch, stage migrated files, commit/push, PR.

These run *after* a migration is proven. Publishing is a deliberate, deterministic
side effect orchestrated by ``evidiff publish`` rather than a step the migration
model gets to choose — we never let the model freelance a ``git push``. The tools
are still first-class registry entries (typed I/O, side-effect/risk metadata) and
shell out to ``git`` and the authenticated ``gh`` CLI.

Every tool takes ``dry_run`` so the whole flow can be exercised (and tested)
without touching the network or creating real branches/PRs.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from evidiff.runtime.registry import AgentState, RiskLevel, SideEffect, ToolSpec


def _run(cmd: list[str], cwd: str | None = None, dry_run: bool = False) -> dict:
    """Run a subprocess command, or echo it under dry_run. Injectable for tests."""
    if dry_run:
        return {"returncode": 0, "stdout": "[dry-run] " + " ".join(cmd), "stderr": ""}
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return {"returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}


class CommandOutput(BaseModel):
    ok: bool = False
    stdout: str = ""
    stderr: str = ""
    detail: str = ""
    url: str = ""


class CloneRepoInput(BaseModel):
    repo: str = ""   # OWNER/REPO or full URL
    ref: str = ""    # base branch to clone (optional)
    dest: str = ""   # destination directory
    dry_run: bool = False


async def clone_repo(args: CloneRepoInput) -> CommandOutput:
    cmd = ["gh", "repo", "clone", args.repo, args.dest]
    if args.ref:
        cmd += ["--", "--branch", args.ref]
    r = _run(cmd, dry_run=args.dry_run)
    return CommandOutput(ok=r["returncode"] == 0, stdout=r["stdout"],
                         stderr=r["stderr"], detail=" ".join(cmd))


class BranchInput(BaseModel):
    repo_root: str = ""
    branch: str = ""
    dry_run: bool = False


async def create_branch(args: BranchInput) -> CommandOutput:
    cmd = ["git", "-C", args.repo_root, "checkout", "-b", args.branch]
    r = _run(cmd, dry_run=args.dry_run)
    return CommandOutput(ok=r["returncode"] == 0, stdout=r["stdout"],
                         stderr=r["stderr"], detail=" ".join(cmd))


class StageFilesInput(BaseModel):
    repo_root: str = ""           # the clone to write into
    source_root: str = ""         # the proven workspace to copy migrated files from
    files: list[str] = Field(default_factory=list)  # repo-relative paths
    dry_run: bool = False


async def stage_files(args: StageFilesInput) -> CommandOutput:
    """Copy the migrated files from the proven workspace into the clone, then stage."""
    copied: list[str] = []
    for rel in args.files:
        src = Path(args.source_root) / rel
        dst = Path(args.repo_root) / rel
        if not src.is_file():
            return CommandOutput(ok=False, stderr=f"missing migrated file: {rel}",
                                 detail=str(src))
        if not args.dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        copied.append(rel)
    r = _run(["git", "-C", args.repo_root, "add", "-A"], dry_run=args.dry_run)
    return CommandOutput(ok=r["returncode"] == 0, stdout="staged: " + ", ".join(copied),
                         stderr=r["stderr"], detail="git add -A")


class CommitPushInput(BaseModel):
    repo_root: str = ""
    branch: str = ""
    message: str = ""
    dry_run: bool = False


async def commit_push(args: CommitPushInput) -> CommandOutput:
    commit = _run(["git", "-C", args.repo_root, "commit", "-m", args.message],
                  dry_run=args.dry_run)
    if commit["returncode"] != 0:
        return CommandOutput(ok=False, stdout=commit["stdout"], stderr=commit["stderr"],
                             detail="git commit")
    push = _run(["git", "-C", args.repo_root, "push", "-u", "origin", args.branch],
                dry_run=args.dry_run)
    return CommandOutput(ok=push["returncode"] == 0,
                         stdout=commit["stdout"] + push["stdout"],
                         stderr=push["stderr"], detail="git commit && git push")


class OpenPullRequestInput(BaseModel):
    repo: str = ""
    base: str = "main"
    head: str = ""
    title: str = ""
    body_file: str = ""
    dry_run: bool = False


async def open_pull_request(args: OpenPullRequestInput) -> CommandOutput:
    cmd = ["gh", "pr", "create", "--repo", args.repo, "--base", args.base,
           "--head", args.head, "--title", args.title, "--body-file", args.body_file]
    r = _run(cmd, dry_run=args.dry_run)
    # gh prints the PR URL on stdout on success.
    url = ""
    for line in (r["stdout"] or "").splitlines():
        if line.startswith("https://"):
            url = line.strip()
            break
    return CommandOutput(ok=r["returncode"] == 0, stdout=r["stdout"],
                         stderr=r["stderr"], detail=" ".join(cmd), url=url)


def _spec(name, description, input_model, impl) -> ToolSpec:
    return ToolSpec(
        name=name,
        namespace="github",
        description=description,
        input_model=input_model,
        output_model=CommandOutput,
        side_effect=SideEffect.NETWORK,
        risk_level=RiskLevel.NETWORK,
        # Not visible to the migration state machine: publishing is a deliberate
        # post-proof action, orchestrated by `evidiff publish`, never chosen mid-run.
        visible_in_states=[AgentState.DONE],
    ).with_impl(impl)


github_tools = [
    _spec("github.clone_repo", "Clone a GitHub repository for publishing", CloneRepoInput, clone_repo),
    _spec("github.create_branch", "Create a new branch in a local clone", BranchInput, create_branch),
    _spec("github.stage_files", "Copy proven migrated files into the clone and stage them", StageFilesInput, stage_files),
    _spec("github.commit_push", "Commit staged changes and push the branch", CommitPushInput, commit_push),
    _spec("github.open_pull_request", "Open a pull request with the migration dossier as its body", OpenPullRequestInput, open_pull_request),
]
