"""Repo tools: search_text, read_files, git_diff."""

from __future__ import annotations

import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel, AgentState


class SearchTextInput(BaseModel):
    repo_root: str = "."
    pattern: str = ""
    include: str = "*.py"


class SearchResult(BaseModel):
    file: str = ""
    line: int = 0
    content: str = ""


class SearchTextOutput(BaseModel):
    matches: list[SearchResult] = Field(default_factory=list)
    total_matches: int = 0


class ReadFilesInput(BaseModel):
    repo_root: str = "."
    file_paths: list[str] = Field(default_factory=list)


class FileContent(BaseModel):
    path: str = ""
    content: str = ""
    exists: bool = True


class ReadFilesOutput(BaseModel):
    files: list[FileContent] = Field(default_factory=list)


class GitDiffInput(BaseModel):
    repo_root: str = "."
    staged: bool = False


class GitDiffOutput(BaseModel):
    diff: str = ""
    has_changes: bool = False


async def search_text(args: SearchTextInput) -> SearchTextOutput:
    """Search for text pattern in repo files."""
    repo = Path(args.repo_root)
    matches = []

    if not repo.exists():
        return SearchTextOutput(matches=[], total_matches=0)

    for py_file in repo.rglob(args.include):
        if ".venv" in str(py_file) or "__pycache__" in str(py_file):
            continue
        try:
            content = py_file.read_text()
        except Exception:
            continue
        for i, line in enumerate(content.splitlines(), 1):
            if args.pattern in line:
                matches.append(SearchResult(
                    file=str(py_file.relative_to(repo)),
                    line=i,
                    content=line.strip(),
                ))

    return SearchTextOutput(matches=matches, total_matches=len(matches))


async def read_files(args: ReadFilesInput) -> ReadFilesOutput:
    """Read content of specified files."""
    repo = Path(args.repo_root)
    files = []

    for fp in args.file_paths:
        full = repo / fp
        if full.exists():
            files.append(FileContent(
                path=fp,
                content=full.read_text(),
                exists=True,
            ))
        else:
            files.append(FileContent(path=fp, content="", exists=False))

    return ReadFilesOutput(files=files)


async def git_diff(args: GitDiffInput) -> GitDiffOutput:
    """Get git diff of current changes."""
    repo = Path(args.repo_root)
    if not repo.exists():
        return GitDiffOutput(diff="", has_changes=False)

    try:
        cmd = ["git", "diff"]
        if args.staged:
            cmd.append("--staged")
        result = subprocess.run(
            cmd, cwd=str(repo), capture_output=True, text=True, timeout=10
        )
        diff = result.stdout
        return GitDiffOutput(diff=diff, has_changes=bool(diff.strip()))
    except Exception:
        return GitDiffOutput(diff="", has_changes=False)


repo_tools: list[ToolSpec] = [
    ToolSpec(
        name="repo.search_text",
        namespace="repo",
        description="Search for text pattern in repo files",
        input_model=SearchTextInput,
        output_model=SearchTextOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.MAP_IMPACT, AgentState.EXTRACT_RULES, AgentState.VERIFY, AgentState.REVIEW],
    ).with_impl(search_text),
    ToolSpec(
        name="repo.read_files",
        namespace="repo",
        description="Read content of specified files",
        input_model=ReadFilesInput,
        output_model=ReadFilesOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.MAP_IMPACT, AgentState.VERIFY, AgentState.REVIEW],
    ).with_impl(read_files),
    ToolSpec(
        name="repo.git_diff",
        namespace="repo",
        description="Get git diff of current changes",
        input_model=GitDiffInput,
        output_model=GitDiffOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.VERIFY, AgentState.REVIEW],
    ).with_impl(git_diff),
]
