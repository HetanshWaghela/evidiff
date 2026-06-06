"""Dependency tools: read_manifest, read_lockfile, locate_dependency."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel, AgentState


# --- Input/Output Models ---


class ReadManifestInput(BaseModel):
    repo_root: str = "."
    manifest_name: str = "requirements.txt"


class DependencyInfo(BaseModel):
    name: str
    version_spec: str
    line: str


class ReadManifestOutput(BaseModel):
    found: bool = False
    manifest_path: str = ""
    dependencies: list[DependencyInfo] = Field(default_factory=list)
    raw_content: str = ""


class ReadLockfileInput(BaseModel):
    repo_root: str = "."
    lockfile_name: str = ""


class ReadLockfileOutput(BaseModel):
    found: bool = False
    lockfile_path: str = ""
    raw_content: str = ""


class LocateDependencyInput(BaseModel):
    repo_root: str = "."
    dep_name: str = ""


class LocateDependencyOutput(BaseModel):
    found: bool = False
    locations: list[dict[str, Any]] = Field(default_factory=list)


# --- Tool Implementations ---


async def read_manifest(args: ReadManifestInput) -> ReadManifestOutput:
    """Read dependency manifest (requirements.txt, pyproject.toml, etc.)."""
    repo = Path(args.repo_root)
    manifest = repo / args.manifest_name

    if not manifest.exists():
        return ReadManifestOutput(found=False)

    raw = manifest.read_text()
    deps = []

    if args.manifest_name == "requirements.txt":
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("-"):
                continue
            if "==" in line:
                name, ver = line.split("==", 1)
            elif ">=" in line:
                name, ver = line.split(">=", 1)
            elif "<=" in line:
                name, ver = line.split("<=", 1)
            elif "~=" in line:
                name, ver = line.split("~=", 1)
            elif "!=" in line:
                name, ver = line.split("!=", 1)
            else:
                name, ver = line, "*"
            deps.append(DependencyInfo(name=name.strip(), version_spec=ver.strip(), line=line))

    elif args.manifest_name == "pyproject.toml":
        # Simple parsing for [project.dependencies]
        in_deps = False
        for line in raw.splitlines():
            stripped = line.strip()
            if stripped.startswith("[project.dependencies]") or stripped == "dependencies = [":
                in_deps = True
                continue
            if in_deps:
                if stripped == "]":
                    break
                cleaned = stripped.strip('",')
                if cleaned:
                    if ">=" in cleaned:
                        name, ver = cleaned.split(">=", 1)
                    elif "==" in cleaned:
                        name, ver = cleaned.split("==", 1)
                    else:
                        name, ver = cleaned, "*"
                    deps.append(DependencyInfo(name=name.strip(), version_spec=ver.strip(), line=cleaned))

    return ReadManifestOutput(
        found=True,
        manifest_path=str(manifest),
        dependencies=deps,
        raw_content=raw,
    )


async def read_lockfile(args: ReadLockfileInput) -> ReadLockfileOutput:
    """Read lockfile if it exists."""
    repo = Path(args.repo_root)

    candidates = [args.lockfile_name] if args.lockfile_name else [
        "requirements.lock", "requirements.txt.lock",
        "poetry.lock", "Pipfile.lock", "uv.lock",
    ]

    for name in candidates:
        lockfile = repo / name
        if lockfile.exists():
            return ReadLockfileOutput(
                found=True,
                lockfile_path=str(lockfile),
                raw_content=lockfile.read_text(),
            )

    return ReadLockfileOutput(found=False)


async def locate_dependency(args: LocateDependencyInput) -> LocateDependencyOutput:
    """Locate where a dependency is used in the repo."""
    repo = Path(args.repo_root)
    locations = []

    if not repo.exists():
        return LocateDependencyOutput(found=False)

    for py_file in repo.rglob("*.py"):
        if ".venv" in str(py_file) or "__pycache__" in str(py_file):
            continue
        try:
            content = py_file.read_text()
        except Exception:
            continue
        for i, line in enumerate(content.splitlines(), 1):
            if args.dep_name in line:
                locations.append({
                    "file": str(py_file.relative_to(repo)),
                    "line": i,
                    "content": line.strip(),
                })

    return LocateDependencyOutput(
        found=len(locations) > 0,
        locations=locations,
    )


# --- Tool Specs ---


dependency_tools: list[ToolSpec] = [
    ToolSpec(
        name="dependency.read_manifest",
        namespace="dependency",
        description="Read dependency manifest (requirements.txt, pyproject.toml)",
        input_model=ReadManifestInput,
        output_model=ReadManifestOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DISCOVER_REPO, AgentState.MAP_IMPACT],
    ).with_impl(read_manifest),
    ToolSpec(
        name="dependency.read_lockfile",
        namespace="dependency",
        description="Read lockfile if present",
        input_model=ReadLockfileInput,
        output_model=ReadLockfileOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DISCOVER_REPO],
    ).with_impl(read_lockfile),
    ToolSpec(
        name="dependency.locate_dependency",
        namespace="dependency",
        description="Find where a dependency is used in the repo",
        input_model=LocateDependencyInput,
        output_model=LocateDependencyOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DISCOVER_REPO, AgentState.MAP_IMPACT],
    ).with_impl(locate_dependency),
]
