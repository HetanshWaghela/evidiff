"""Small deterministic Tier B primitives that keep the large registry useful."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.runtime.paths import is_within
from evidiff.runtime.registry import AgentState, RiskLevel, SideEffect, ToolSpec


class RepoRootInput(BaseModel):
    repo_root: str = "."


class ManagersOutput(BaseModel):
    managers: list[str] = Field(default_factory=list)


class DependenciesOutput(BaseModel):
    dependencies: list[str] = Field(default_factory=list)


class CompareVersionsInput(BaseModel):
    current: str
    target: str


class CompareVersionsOutput(BaseModel):
    relation: str


class TreeOutput(BaseModel):
    files: list[str] = Field(default_factory=list)
    total: int = 0


class StackOutput(BaseModel):
    languages: list[str] = Field(default_factory=list)
    package_managers: list[str] = Field(default_factory=list)


class RepoPathInput(BaseModel):
    repo_root: str = "."
    path: str


class TextOutput(BaseModel):
    content: str = ""
    exists: bool = False


class PathsOutput(BaseModel):
    paths: list[str] = Field(default_factory=list)


class GitStatusOutput(BaseModel):
    porcelain: str = ""
    clean: bool = True


class SourcesInput(BaseModel):
    source_cards: list[dict[str, Any]] = Field(default_factory=list)


class SourcesOutput(BaseModel):
    source_cards: list[dict[str, Any]] = Field(default_factory=list)
    removed_count: int = 0


class ArtifactPathInput(BaseModel):
    path: str


class JsonOutput(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)


async def detect_managers(args: RepoRootInput) -> ManagersOutput:
    root = Path(args.repo_root)
    markers = {
        "pip": ["requirements.txt", "pyproject.toml"],
        "npm": ["package.json"],
        "cargo": ["Cargo.toml"],
        "bundler": ["Gemfile"],
    }
    return ManagersOutput(
        managers=[name for name, files in markers.items() if any((root / f).exists() for f in files)]
    )


async def list_dependencies(args: RepoRootInput) -> DependenciesOutput:
    requirements = Path(args.repo_root) / "requirements.txt"
    if not requirements.exists():
        return DependenciesOutput()
    dependencies = [
        line.strip()
        for line in requirements.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    return DependenciesOutput(dependencies=dependencies)


def _version_tuple(value: str) -> tuple[int, ...]:
    parts = []
    for part in value.lstrip("v").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple(parts)


async def compare_versions(args: CompareVersionsInput) -> CompareVersionsOutput:
    current, target = _version_tuple(args.current), _version_tuple(args.target)
    return CompareVersionsOutput(
        relation="upgrade" if target > current else "downgrade" if target < current else "equal"
    )


async def build_tree(args: RepoRootInput) -> TreeOutput:
    root = Path(args.repo_root).resolve()
    files = sorted(
        str(path.relative_to(root))
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.parts and ".venv" not in path.parts
    )
    return TreeOutput(files=files, total=len(files))


async def detect_stack(args: RepoRootInput) -> StackOutput:
    root = Path(args.repo_root)
    languages = []
    for suffix, language in {".py": "python", ".ts": "typescript", ".js": "javascript", ".rs": "rust"}.items():
        if next(root.rglob(f"*{suffix}"), None):
            languages.append(language)
    managers = await detect_managers(args)
    return StackOutput(languages=languages, package_managers=managers.managers)


def _repo_path(repo_root: str, relative_path: str) -> Path:
    root = Path(repo_root).resolve()
    target = (root / relative_path).resolve()
    if not is_within(target, root):
        raise ValueError(f"Path escapes repository root: {relative_path}")
    return target


async def read_file(args: RepoPathInput) -> TextOutput:
    path = _repo_path(args.repo_root, args.path)
    return TextOutput(content=path.read_text() if path.is_file() else "", exists=path.is_file())


async def find_configs(args: RepoRootInput) -> PathsOutput:
    root = Path(args.repo_root).resolve()
    names = {"pyproject.toml", "setup.cfg", "package.json", "Cargo.toml", "Dockerfile", "Makefile"}
    return PathsOutput(paths=sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.name in names))


async def find_entrypoints(args: RepoRootInput) -> PathsOutput:
    root = Path(args.repo_root).resolve()
    candidates = {"main.py", "cli.py", "__main__.py", "index.ts", "index.js"}
    return PathsOutput(paths=sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.name in candidates))


async def git_status(args: RepoRootInput) -> GitStatusOutput:
    result = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=args.repo_root,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"git status exited {result.returncode}")
    return GitStatusOutput(porcelain=result.stdout, clean=not bool(result.stdout.strip()))


async def dedupe_sources(args: SourcesInput) -> SourcesOutput:
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for card in args.source_cards:
        key = str(card.get("url") or card.get("content_hash") or card.get("id") or card)
        if key not in seen:
            unique.append(card)
            seen.add(key)
    return SourcesOutput(source_cards=unique, removed_count=len(args.source_cards) - len(unique))


async def read_json_artifact(args: ArtifactPathInput) -> JsonOutput:
    path = Path(args.path).resolve()
    # Escaping the workspace is a real boundary violation: always fail closed.
    if not is_within(path, Path.cwd()):
        raise ValueError(f"Artifact path outside current workspace: {args.path}")
    # A not-yet-written (or directory) artifact is not an error for a read tool:
    # the model often probes for an evidence graph before one exists. Return an
    # empty payload so speculative reads don't pollute the run with hard errors.
    if not path.is_file():
        return JsonOutput(data={})
    return JsonOutput(data=json.loads(path.read_text()))


def _spec(
    name: str,
    namespace: str,
    description: str,
    input_model: type[BaseModel],
    output_model: type[BaseModel],
    impl: Any,
    states: list[AgentState],
) -> ToolSpec:
    return ToolSpec(
        name=name,
        namespace=namespace,
        description=description,
        input_model=input_model,
        output_model=output_model,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=states,
        support_tier="B",
    ).with_impl(impl)


tier_b_tools = [
    _spec("dependency.detect_managers", "dependency", "Detect package managers from repository markers", RepoRootInput, ManagersOutput, detect_managers, [AgentState.DISCOVER_REPO]),
    _spec("dependency.list_dependencies", "dependency", "List requirements.txt dependency declarations", RepoRootInput, DependenciesOutput, list_dependencies, [AgentState.DISCOVER_REPO]),
    _spec("dependency.compare_versions", "dependency", "Compare normalized dependency versions", CompareVersionsInput, CompareVersionsOutput, compare_versions, [AgentState.DISCOVER_REPO]),
    _spec("repo.build_tree", "repo", "Build a bounded repository file tree", RepoRootInput, TreeOutput, build_tree, [AgentState.DISCOVER_REPO]),
    _spec("repo.detect_stack", "repo", "Detect repository languages and package managers", RepoRootInput, StackOutput, detect_stack, [AgentState.DISCOVER_REPO]),
    _spec("repo.read_file", "repo", "Read one repository-contained file", RepoPathInput, TextOutput, read_file, [AgentState.DISCOVER_REPO, AgentState.MAP_IMPACT, AgentState.REVIEW]),
    _spec("repo.find_configs", "repo", "Find common repository configuration files", RepoRootInput, PathsOutput, find_configs, [AgentState.DISCOVER_REPO, AgentState.MAP_IMPACT]),
    _spec("repo.find_entrypoints", "repo", "Find likely repository entrypoints", RepoRootInput, PathsOutput, find_entrypoints, [AgentState.DISCOVER_REPO]),
    _spec("repo.git_status", "repo", "Read git porcelain status", RepoRootInput, GitStatusOutput, git_status, [AgentState.REVIEW]),
    _spec("research.dedupe_sources", "research", "Deduplicate structured source cards", SourcesInput, SourcesOutput, dedupe_sources, [AgentState.RESEARCH_UPSTREAM]),
    _spec("report.read_evidence_graph", "report", "Read a repository-contained evidence graph", ArtifactPathInput, JsonOutput, read_json_artifact, [AgentState.PLAN_RECIPE, AgentState.REVIEW]),
    _spec("tests.read_report", "tests", "Read a repository-contained JSON test report", ArtifactPathInput, JsonOutput, read_json_artifact, [AgentState.VERIFY, AgentState.REVIEW, AgentState.ANALYZE_FAILURE]),
]
