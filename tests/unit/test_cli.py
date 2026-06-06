"""CLI smoke tests."""

from __future__ import annotations

from pathlib import Path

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


def test_cli_run_honors_repo_argument() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["run", "--repo", "/definitely/not/a/repository"])
    assert result.exit_code != 0
    assert "Repository does not exist" in result.output


def test_cli_live_groq_requires_api_key(monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    runner = CliRunner()
    repo = str(Path("tests/fixtures/shop_app").resolve())
    with runner.isolated_filesystem():
        result = runner.invoke(
            main,
            ["run", "--repo", repo, "--live-groq", "--provider", "groq", "--allow-network"],
        )
    assert result.exit_code != 0
    assert "GROQ_API_KEY is required" in result.output


def test_cli_live_opencode_requires_api_key(monkeypatch) -> None:
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    runner = CliRunner()
    repo = str(Path("tests/fixtures/shop_app").resolve())
    with runner.isolated_filesystem():
        # opencode is the default live provider
        result = runner.invoke(
            main,
            ["run", "--repo", repo, "--live-groq", "--allow-network"],
        )
    assert result.exit_code != 0
    assert "OPENCODE_API_KEY is required" in result.output


def test_cli_live_groq_requires_explicit_network_permission(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    runner = CliRunner()
    result = runner.invoke(main, ["run", "--live-groq"])
    assert result.exit_code != 0
    assert "explicit network permission" in result.output


def test_cli_eval_command(monkeypatch) -> None:
    from evidiff.evaluators.runner import EvalReport

    monkeypatch.setattr(
        "evidiff.evaluators.runner.EvalRunner.run_cases",
        lambda *_args, **_kwargs: EvalReport(
            run_id="successful_eval",
            passed_count=2,
            failed_count=0,
        ),
    )
    runner = CliRunner()
    result = runner.invoke(main, ["eval"])
    assert result.exit_code == 0


def test_cli_eval_exits_nonzero_when_any_case_fails(monkeypatch) -> None:
    from evidiff.evaluators.runner import EvalReport

    monkeypatch.setattr(
        "evidiff.evaluators.runner.EvalRunner.run_cases",
        lambda *_args, **_kwargs: EvalReport(
            run_id="failed_eval",
            passed_count=1,
            failed_count=1,
        ),
    )
    runner = CliRunner()
    result = runner.invoke(main, ["eval"])
    assert result.exit_code != 0
    assert "evaluation case(s) failed" in result.output
