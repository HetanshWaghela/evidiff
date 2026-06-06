"""Repo tools: search_text, read_files, git_diff."""

from __future__ import annotations

import subprocess
import hashlib
import shutil
from pathlib import Path

from pydantic import BaseModel, Field

from evidiff.runtime.paths import is_within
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


class PrepareWorkspaceInput(BaseModel):
    source_repo: str = ""
    workspace_root: str = "artifacts/runs/demo_paymentsdk/workspace/repo"
    dependency_name: str = "paymentsdk"


class PrepareWorkspaceOutput(BaseModel):
    prepared: bool = False
    workspace_root: str = ""
    original_tree_hash: str = ""
    source_repo: str = ""


def _workspace_uses_pydantic(workspace: Path) -> bool:
    """Return True if the workspace contains references to pydantic.

    Checks requirements.txt / pyproject.toml for a 'pydantic' entry, and
    falls back to scanning *.py files for 'import pydantic' or 'from pydantic'.
    """
    for dep_file in (workspace / "requirements.txt", workspace / "pyproject.toml"):
        if dep_file.exists():
            try:
                text = dep_file.read_text().lower()
                if "pydantic" in text:
                    return True
            except Exception:
                pass
    for py_file in workspace.rglob("*.py"):
        if ".evidiff_support" in py_file.parts:
            continue
        try:
            text = py_file.read_text()
            if "import pydantic" in text or "from pydantic" in text:
                return True
        except Exception:
            pass
    return False


def _tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


async def prepare_workspace(args: PrepareWorkspaceInput) -> PrepareWorkspaceOutput:
    """Create a fresh isolated repository copy for a migration run."""
    source = Path(args.source_repo).resolve()
    workspace = Path(args.workspace_root).resolve()
    artifact_runs = (Path.cwd() / "artifacts" / "runs").resolve()
    if not source.is_dir():
        return PrepareWorkspaceOutput(source_repo=str(source))
    if not is_within(workspace, artifact_runs):
        raise ValueError("workspace_root must be inside artifacts/runs")
    # Guard against a self-recursive copy: if the workspace lives inside the
    # source tree (e.g. source_repo is the project root), copytree would copy
    # the workspace into itself indefinitely. Refuse so the model re-selects a
    # concrete target repository (e.g. the path named in the run goal).
    if is_within(workspace, source) or is_within(source, workspace):
        raise ValueError(
            "source_repo must be a concrete target repository, not a parent of "
            "the workspace; pass the repository path named in the goal"
        )

    if workspace.exists():
        shutil.rmtree(workspace)
    workspace.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        source,
        workspace,
        ignore=shutil.ignore_patterns(
            ".git", "artifacts", ".venv", "__pycache__", "*.pyc",
            ".ruff_cache", ".pytest_cache", "node_modules",
        ),
    )

    # A deterministic test-only SDK makes the migrated fixture executable
    # without adding a live third-party dependency to the submission.
    support = workspace / ".evidiff_support"
    support.mkdir()
    (support / "paymentsdk.py").write_text(
        "class _Endpoint:\n"
        "    def create(self, **kwargs):\n"
        "        return kwargs\n\n"
        "class PaymentClient:\n"
        "    def __init__(self, api_key):\n"
        "        self.api_key = api_key\n"
        "        self.charges = _Endpoint()\n"
        "        self.refunds = _Endpoint()\n"
    )
    # Inject the strict pydantic v2 shim whenever the copied workspace
    # actually uses pydantic — regardless of what dependency_name the model
    # passed.  This guards against the model calling prepare_workspace with
    # dependency_name="paymentsdk" for a pydantic migration run.
    _uses_pydantic = _workspace_uses_pydantic(workspace) or args.dependency_name == "pydantic"
    if _uses_pydantic:
        # Strict v2-only pydantic shim: raises AttributeError for v1 methods
        # so pre-migration tests fail and post-migration tests (using model_dump etc.) pass.
        (support / "pydantic.py").write_text(
            "import copy, json\n\n"
            "def Field(*args, **kwargs):\n"
            "    return None\n\n"
            "class BaseModel:\n"
            "    def __init__(self, **data):\n"
            "        for k, v in data.items():\n"
            "            setattr(self, k, v)\n\n"
            "    def model_dump(self):\n"
            "        return {k: v for k, v in self.__dict__.items()}\n\n"
            "    def model_dump_json(self):\n"
            "        return json.dumps(self.model_dump())\n\n"
            "    def model_copy(self, **kwargs):\n"
            "        return copy.deepcopy(self)\n\n"
            "    @classmethod\n"
            "    def model_validate(cls, data):\n"
            "        return cls(**data)\n\n"
            "    @classmethod\n"
            "    def model_validate_json(cls, json_str):\n"
            "        return cls.model_validate(json.loads(json_str))\n"
        )
    return PrepareWorkspaceOutput(
        prepared=True,
        workspace_root=str(workspace),
        original_tree_hash=_tree_hash(source),
        source_repo=str(source),
    )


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
    repo = Path(args.repo_root).resolve()
    files = []

    for fp in args.file_paths:
        full = (repo / fp).resolve()
        if not is_within(full, repo):
            raise ValueError(f"File path escapes repository root: {fp}")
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
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"git diff exited {result.returncode}")
        diff = result.stdout
        return GitDiffOutput(diff=diff, has_changes=bool(diff.strip()))
    except Exception as exc:
        raise RuntimeError(f"Unable to read git diff: {exc}") from exc


repo_tools: list[ToolSpec] = [
    ToolSpec(
        name="repo.prepare_workspace",
        namespace="repo",
        description="Create an isolated run-local repository workspace",
        input_model=PrepareWorkspaceInput,
        output_model=PrepareWorkspaceOutput,
        side_effect=SideEffect.ARTIFACT_WRITE,
        risk_level=RiskLevel.WRITE,
        visible_in_states=[AgentState.INIT, AgentState.DISCOVER_REPO],
    ).with_impl(prepare_workspace),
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
