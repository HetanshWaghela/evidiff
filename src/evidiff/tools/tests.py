"""Test tools: detect_commands, select_impacted_tests, run_unit_tests, analyze_failures."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel, AgentState


class DetectCommandsInput(BaseModel):
    repo_root: str = "."


class TestCommand(BaseModel):
    name: str = ""
    command: str = ""
    type: str = "pytest"


class DetectCommandsOutput(BaseModel):
    commands: list[TestCommand] = Field(default_factory=list)
    has_pytest: bool = False


class SelectImpactedTestsInput(BaseModel):
    changed_files: list[str] = Field(default_factory=list)
    usage_matches: list[dict[str, Any]] = Field(default_factory=list)
    repo_root: str = "."


class SelectImpactedTestsOutput(BaseModel):
    selected_tests: list[str] = Field(default_factory=list)
    rationale: str = ""


class RunCommandInput(BaseModel):
    command: str = ""
    repo_root: str = "."
    timeout_seconds: int = 60


class RunCommandOutput(BaseModel):
    exit_code: int = -1
    stdout: str = ""
    stderr: str = ""
    passed: bool = False
    duration_seconds: float = 0.0


class AnalyzeFailuresInput(BaseModel):
    test_output: str = ""
    exit_code: int = -1


class TestFailureAnalysis(BaseModel):
    test_name: str = ""
    error_message: str = ""
    file_path: str = ""


class AnalyzeFailuresOutput(BaseModel):
    failures: list[TestFailureAnalysis] = Field(default_factory=list)
    total_failures: int = 0
    root_cause_hint: str = ""


async def detect_commands(args: DetectCommandsInput) -> DetectCommandsOutput:
    """Detect available test commands in the repo."""
    repo = Path(args.repo_root)
    commands = []

    # Check for pytest.ini, setup.cfg, pyproject.toml
    has_pytest_config = any((repo / f).exists() for f in [
        "pytest.ini", "setup.cfg", "pyproject.toml", "conftest.py"
    ])

    # Check for test files
    test_files = list(repo.rglob("test_*.py")) + list(repo.rglob("*_test.py"))
    has_test_files = len(test_files) > 0

    if has_test_files or has_pytest_config:
        commands.append(TestCommand(
            name="pytest",
            command="python -m pytest",
            type="pytest",
        ))

    if (repo / "Makefile").exists():
        content = (repo / "Makefile").read_text()
        if "test:" in content:
            commands.append(TestCommand(
                name="make test",
                command="make test",
                type="make",
            ))

    return DetectCommandsOutput(
        commands=commands,
        has_pytest=any(c.type == "pytest" for c in commands),
    )


async def select_impacted_tests(args: SelectImpactedTestsInput) -> SelectImpactedTestsOutput:
    """Select tests likely to be affected by changes."""
    repo = Path(args.repo_root)
    selected = []

    # Find all test files
    test_files = []
    for tf in repo.rglob("test_*.py"):
        test_files.append(str(tf.relative_to(repo)))
    for tf in repo.rglob("*_test.py"):
        test_files.append(str(tf.relative_to(repo)))

    if not test_files:
        return SelectImpactedTestsOutput(selected_tests=[], rationale="No test files found")

    # Match by changed files
    for changed in args.changed_files:
        for test in test_files:
            # Same directory or name match
            if changed.rsplit("/", 1)[0] in test or Path(changed).stem in test:
                if test not in selected:
                    selected.append(test)

    # If no matches, select all tests
    if not selected:
        selected = test_files

    return SelectImpactedTestsOutput(
        selected_tests=selected,
        rationale=f"Selected {len(selected)} tests from {len(test_files)} total",
    )


async def run_unit_tests(args: RunCommandInput) -> RunCommandOutput:
    """Run test command and capture output."""
    import time
    start = time.time()

    try:
        result = subprocess.run(
            args.command,
            shell=True,
            cwd=args.repo_root,
            capture_output=True,
            text=True,
            timeout=args.timeout_seconds,
        )
        duration = time.time() - start

        return RunCommandOutput(
            exit_code=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
            passed=result.returncode == 0,
            duration_seconds=round(duration, 2),
        )
    except subprocess.TimeoutExpired:
        return RunCommandOutput(
            exit_code=-1,
            stdout="",
            stderr=f"Command timed out after {args.timeout_seconds}s",
            passed=False,
            duration_seconds=args.timeout_seconds,
        )
    except Exception as e:
        return RunCommandOutput(
            exit_code=-1,
            stdout="",
            stderr=str(e),
            passed=False,
            duration_seconds=0.0,
        )


async def analyze_failures(args: AnalyzeFailuresInput) -> AnalyzeFailuresOutput:
    """Analyze test failures from output."""
    failures = []
    lines = args.test_output.split("\n")

    for line in lines:
        line = line.strip()
        if "FAILED" in line:
            parts = line.split("::")
            if len(parts) >= 2:
                test_name = parts[-1].replace(" FAILED", "")
                file_path = parts[0].replace("FAILED ", "")
                failures.append(TestFailureAnalysis(
                    test_name=test_name,
                    error_message=line,
                    file_path=file_path,
                ))
        elif "Error:" in line or "assert" in line.lower():
            if failures:
                failures[-1].error_message += f"\n{line}"

    root_cause = ""
    if failures:
        root_cause = f"{len(failures)} test(s) failed: {failures[0].test_name}"

    return AnalyzeFailuresOutput(
        failures=failures,
        total_failures=len(failures),
        root_cause_hint=root_cause,
    )


tests_tools: list[ToolSpec] = [
    ToolSpec(
        name="tests.detect_commands",
        namespace="tests",
        description="Detect available test commands in the repo",
        input_model=DetectCommandsInput,
        output_model=DetectCommandsOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.MAP_IMPACT, AgentState.VERIFY],
    ).with_impl(detect_commands),
    ToolSpec(
        name="tests.select_impacted_tests",
        namespace="tests",
        description="Select tests likely affected by changes",
        input_model=SelectImpactedTestsInput,
        output_model=SelectImpactedTestsOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.MAP_IMPACT, AgentState.VERIFY],
    ).with_impl(select_impacted_tests),
    ToolSpec(
        name="tests.run_unit_tests",
        namespace="tests",
        description="Run test command and capture output",
        input_model=RunCommandInput,
        output_model=RunCommandOutput,
        side_effect=SideEffect.SHELL,
        risk_level=RiskLevel.EXEC,
        timeout_seconds=120,
        visible_in_states=[AgentState.VERIFY],
    ).with_impl(run_unit_tests),
    ToolSpec(
        name="tests.analyze_failures",
        namespace="tests",
        description="Analyze test failures from output",
        input_model=AnalyzeFailuresInput,
        output_model=AnalyzeFailuresOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.VERIFY, AgentState.ANALYZE_FAILURE],
    ).with_impl(analyze_failures),
]
