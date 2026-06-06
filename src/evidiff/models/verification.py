"""Verification plane models: VerificationReport, CommandResult, StaticCheckResult, TestFailure."""

from __future__ import annotations

from pydantic import BaseModel, Field


def _new_id(prefix: str) -> str:
    import uuid
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class CommandResult(BaseModel):
    """Result of running a shell command (test, lint, etc.)."""

    command: str = ""
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float = 0.0


class StaticCheckResult(BaseModel):
    """Result of a static analysis check."""

    check_name: str = ""
    passed: bool = True
    message: str = ""


class TestFailure(BaseModel):
    """A specific test failure."""

    test_name: str = ""
    file_path: str = ""
    error_message: str = ""
    stack_trace: str = ""


class VerificationReport(BaseModel):
    """Report from running verification (tests, static checks)."""

    id: str = Field(default_factory=lambda: _new_id("vreport"))
    selected_tests: list[str] = Field(default_factory=list)
    commands_run: list[CommandResult] = Field(default_factory=list)
    static_checks: list[StaticCheckResult] = Field(default_factory=list)
    failures: list[TestFailure] = Field(default_factory=list)
    passed: bool = True
    coverage_notes: list[str] = Field(default_factory=list)
