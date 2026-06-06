"""Tests for PolicyChecker: path escapes, network, shell, risk level."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from evidiff.runtime.errors import PolicyDeniedError
from evidiff.runtime.policy import PolicyChecker, PolicyConfig
from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel


class DummyInput(BaseModel):
    pass


class DummyOutput(BaseModel):
    pass


class ShellInput(BaseModel):
    command: str


class TestPolicyChecker:
    def setup_method(self) -> None:
        self.config = PolicyConfig(
            allow_network=False,
            allow_shell=True,
            repo_root="/tmp/repo",
            artifact_root="/tmp/artifacts",
        )
        self.checker = PolicyChecker(self.config)

    def test_network_denied_when_disabled(self) -> None:
        tool = ToolSpec(
            name="test.net", namespace="test",
            input_model=DummyInput, output_model=DummyOutput,
            side_effect=SideEffect.NETWORK,
        )
        with pytest.raises(PolicyDeniedError, match="Network access denied"):
            self.checker.check_tool(tool, None)

    def test_network_allowed_when_enabled(self) -> None:
        checker = PolicyChecker(PolicyConfig(allow_network=True))
        tool = ToolSpec(
            name="test.net", namespace="test",
            input_model=DummyInput, output_model=DummyOutput,
            side_effect=SideEffect.NETWORK,
        )
        checker.check_tool(tool, None)  # Should not raise

    def test_shell_denied_when_disabled(self) -> None:
        checker = PolicyChecker(PolicyConfig(allow_shell=False))
        tool = ToolSpec(
            name="test.shell", namespace="test",
            input_model=DummyInput, output_model=DummyOutput,
            side_effect=SideEffect.SHELL,
        )
        with pytest.raises(PolicyDeniedError, match="Shell execution denied"):
            checker.check_tool(tool, None)

    def test_destructive_always_denied(self) -> None:
        tool = ToolSpec(
            name="test.destruct", namespace="test",
            input_model=DummyInput, output_model=DummyOutput,
            risk_level=RiskLevel.DESTRUCTIVE,
        )
        with pytest.raises(PolicyDeniedError, match="Destructive"):
            self.checker.check_tool(tool, None)

    def test_read_tool_passes(self) -> None:
        tool = ToolSpec(
            name="test.read", namespace="test",
            input_model=DummyInput, output_model=DummyOutput,
            side_effect=SideEffect.NONE,
            risk_level=RiskLevel.READ,
        )
        self.checker.check_tool(tool, None)  # Should not raise

    def test_file_write_inside_repo(self) -> None:
        self.checker.check_file_write("/tmp/repo/app.py")
        # Should not raise

    def test_file_write_inside_artifacts(self) -> None:
        self.checker.check_file_write("/tmp/artifacts/test.json")
        # Should not raise

    def test_file_write_outside_denied(self) -> None:
        with pytest.raises(PolicyDeniedError, match="outside allowed"):
            self.checker.check_file_write("/etc/passwd")

    def test_sibling_prefix_is_not_inside_repo(self) -> None:
        with pytest.raises(PolicyDeniedError, match="outside allowed"):
            self.checker.check_file_write("/tmp/repository/app.py")

    def test_path_escape_detected(self) -> None:
        with pytest.raises(PolicyDeniedError, match="Path escape"):
            self.checker.check_path_escape("../../etc/passwd", "/tmp/repo")

    def test_path_safe_passes(self) -> None:
        self.checker.check_path_escape("app/payments.py", "/tmp/repo")
        # Should not raise

    def test_allowlisted_shell_command_passes(self) -> None:
        tool = ToolSpec(
            name="test.shell", namespace="test",
            input_model=ShellInput, output_model=DummyOutput,
            side_effect=SideEffect.SHELL,
        )
        self.checker.check_tool(tool, ShellInput(command="/venv/bin/python -m pytest -q"))

    def test_versioned_python_shell_command_passes(self) -> None:
        tool = ToolSpec(
            name="test.shell", namespace="test",
            input_model=ShellInput, output_model=DummyOutput,
            side_effect=SideEffect.SHELL,
        )
        self.checker.check_tool(tool, ShellInput(command="/venv/bin/python3.14 -m pytest -q"))

    def test_unallowlisted_shell_command_is_denied(self) -> None:
        tool = ToolSpec(
            name="test.shell", namespace="test",
            input_model=ShellInput, output_model=DummyOutput,
            side_effect=SideEffect.SHELL,
        )
        with pytest.raises(PolicyDeniedError, match="not allowlisted"):
            self.checker.check_tool(tool, ShellInput(command="python -c 'print(1)'"))
