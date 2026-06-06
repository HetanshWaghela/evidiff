"""Policy layer: path, shell, network, and write checks."""

from __future__ import annotations

import shlex
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from evidiff.runtime.errors import PolicyDeniedError
from evidiff.runtime.paths import is_within
from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel


class PolicyConfig(BaseModel):
    """Configuration for policy checks."""

    allow_network: bool = False
    allow_shell: bool = True
    repo_root: str = "."
    artifact_root: str = "artifacts"
    allowed_shell_commands: list[str] = None

    def model_post_init(self, __context: Any) -> None:
        if self.allowed_shell_commands is None:
            self.allowed_shell_commands = [
                "python -m pytest", "pytest", "python -m ruff",
                "ruff check", "ruff format", "git diff", "git status",
            ]


class PolicyChecker:
    """Centralized policy checks for tool execution."""

    def __init__(self, config: PolicyConfig | None = None) -> None:
        self.config = config or PolicyConfig()

    def check_tool(self, tool: ToolSpec, args: Any) -> None:
        """Run all policy checks for a tool. Raises PolicyDeniedError on failure."""
        self._check_network(tool)
        self._check_shell(tool, args)
        self._check_risk_level(tool)
        self._check_paths(tool, args)

    def _check_network(self, tool: ToolSpec) -> None:
        if tool.side_effect == SideEffect.NETWORK and not self.config.allow_network:
            raise PolicyDeniedError(
                tool.name,
                "Network access denied. Use --allow-network or fixture corpus.",
            )

    def _check_shell(self, tool: ToolSpec, args: Any) -> None:
        if tool.side_effect == SideEffect.SHELL and not self.config.allow_shell:
            raise PolicyDeniedError(tool.name, "Shell execution denied.")
        if tool.side_effect != SideEffect.SHELL:
            return
        command = getattr(args, "command", "")
        try:
            tokens = shlex.split(command)
        except ValueError as exc:
            raise PolicyDeniedError(tool.name, f"Invalid shell command: {exc}") from exc
        if not tokens or not any(
            _command_matches(tokens, shlex.split(allowed))
            for allowed in self.config.allowed_shell_commands
        ):
            raise PolicyDeniedError(tool.name, f"Shell command not allowlisted: {command}")

    def _check_risk_level(self, tool: ToolSpec) -> None:
        if tool.risk_level == RiskLevel.DESTRUCTIVE:
            raise PolicyDeniedError(tool.name, "Destructive operations not allowed.")

    def _check_paths(self, tool: ToolSpec, args: Any) -> None:
        """Enforce read/write roots at the tool boundary."""
        if args is None:
            return
        values = args.model_dump() if hasattr(args, "model_dump") else {}
        read_fields = ("repo_root", "source_repo", "corpus_dir", "cases_path")
        for field in read_fields:
            value = values.get(field)
            if value:
                self.check_file_read(str(value), tool.name)

        if tool.side_effect == SideEffect.ARTIFACT_WRITE:
            for field in ("output_path", "workspace_root"):
                value = values.get(field)
                if value:
                    self.check_file_write(str(value), tool.name)
        elif tool.side_effect == SideEffect.REPO_WRITE:
            repo_root = values.get("repo_root")
            if repo_root:
                self.check_repo_write(str(repo_root), tool.name)

    def check_file_write(self, file_path: str, tool_name: str = "") -> None:
        """Check that a file write is within allowed paths."""
        target = Path(file_path).resolve()
        repo = Path(self.config.repo_root).resolve()
        artifact = Path(self.config.artifact_root).resolve()

        in_repo = is_within(target, repo)
        in_artifacts = is_within(target, artifact)

        if not in_repo and not in_artifacts:
            raise PolicyDeniedError(
                tool_name,
                f"File write outside allowed paths: {file_path}",
            )

    def check_file_read(self, file_path: str, tool_name: str = "") -> None:
        """Check that a read root is within the configured repo or artifact root."""
        target = Path(file_path).resolve()
        repo = Path(self.config.repo_root).resolve()
        artifact = Path(self.config.artifact_root).resolve()
        if not is_within(target, repo) and not is_within(target, artifact):
            raise PolicyDeniedError(tool_name, f"File read outside allowed paths: {file_path}")

    def check_repo_write(self, repo_root: str, tool_name: str = "") -> None:
        """Automatic repository writes are limited to isolated artifact workspaces."""
        target = Path(repo_root).resolve()
        artifact = Path(self.config.artifact_root).resolve()
        if not is_within(target, artifact):
            raise PolicyDeniedError(
                tool_name,
                f"Repository write outside isolated artifact workspace: {repo_root}",
            )

    def check_path_escape(self, relative_path: str, base_dir: str) -> None:
        """Check that a path doesn't escape the base directory."""
        target = (Path(base_dir) / relative_path).resolve()
        base = Path(base_dir).resolve()

        if not is_within(target, base):
            raise PolicyDeniedError(
                "path_check",
                f"Path escape detected: {relative_path}",
            )


def _command_matches(tokens: list[str], allowed: list[str]) -> bool:
    """Match an argv command against a configured allowlist entry.

    Uses prefix matching so 'python -m pytest -v' matches 'python -m pytest'.
    Blocks shell metacharacters in arguments to prevent injection via
    '; rm -rf /', '| cat /etc/passwd', '$(evil)', etc.
    """
    if not allowed or len(tokens) < len(allowed):
        return False
    actual = tokens[:len(allowed)]
    if _normalized_executable(actual[0]) != _normalized_executable(allowed[0]):
        return False
    if actual[1:] != allowed[1:]:
        return False
    # Block shell metacharacters in extra arguments beyond the allowlist prefix
    _SHELL_META = set(";|&$`><\n\r\\")
    for token in tokens[len(allowed):]:
        if any(c in _SHELL_META for c in token):
            return False
    return True


def _normalized_executable(command: str) -> str:
    """Treat versioned Python executables as the allowlisted Python interpreter."""
    name = Path(command).name
    if re.fullmatch(r"python(?:\d+(?:\.\d+)?)?", name):
        return "python"
    return name
