"""CLI smoke tests."""

from __future__ import annotations

from click.testing import CliRunner

from evidiff.cli import main


def test_cli_help() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "evidiff" in result.output.lower() or "evidence" in result.output.lower()


def test_cli_version() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["--version"])
    assert result.exit_code == 0
    assert "0.1.0" in result.output


def test_cli_tools_command() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["tools"])
    assert result.exit_code == 0


def test_cli_run_command() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["run"])
    assert result.exit_code == 0


def test_cli_eval_command() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["eval"])
    assert result.exit_code == 0
