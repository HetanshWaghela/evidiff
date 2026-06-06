"""Policy layer: path, shell, network, and write checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel

from evidiff.runtime.errors import PolicyDeniedError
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
        self._check_shell(tool)
        self._check_risk_level(tool)

    def _check_network(self, tool: ToolSpec) -> None:
        if tool.side_effect == SideEffect.NETWORK and not self.config.allow_network:
            raise PolicyDeniedError(
                tool.name,
                "Network access denied. Use --allow-network or fixture corpus.",
            )

    def _check_shell(self, tool: ToolSpec) -> None:
        if tool.side_effect == SideEffect.SHELL and not self.config.allow_shell:
            raise PolicyDeniedError(tool.name, "Shell execution denied.")

    def _check_risk_level(self, tool: ToolSpec) -> None:
        if tool.risk_level == RiskLevel.DESTRUCTIVE:
            raise PolicyDeniedError(tool.name, "Destructive operations not allowed.")

    def check_file_write(self, file_path: str, tool_name: str = "") -> None:
        """Check that a file write is within allowed paths."""
        target = Path(file_path).resolve()
        repo = Path(self.config.repo_root).resolve()
        artifact = Path(self.config.artifact_root).resolve()

        in_repo = str(target).startswith(str(repo))
        in_artifacts = str(target).startswith(str(artifact))

        if not in_repo and not in_artifacts:
            raise PolicyDeniedError(
                tool_name,
                f"File write outside allowed paths: {file_path}",
            )

    def check_path_escape(self, relative_path: str, base_dir: str) -> None:
        """Check that a path doesn't escape the base directory."""
        target = (Path(base_dir) / relative_path).resolve()
        base = Path(base_dir).resolve()

        if not str(target).startswith(str(base)):
            raise PolicyDeniedError(
                "path_check",
                f"Path escape detected: {relative_path}",
            )
