"""Eval tools: load_cases, run_case, score_*, write_report."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel, AgentState


# --- Input/Output Models ---


class LoadCasesInput(BaseModel):
    cases_path: str = "evals/cases.yaml"


class LoadCasesOutput(BaseModel):
    cases: list[dict[str, Any]] = Field(default_factory=list)
    total: int = 0


class RunCaseInput(BaseModel):
    case_id: str = ""
    trace: dict[str, Any] = Field(default_factory=dict)


class RunCaseOutput(BaseModel):
    case_id: str = ""
    passed: bool = False
    score: float = 0.0
    details: str = ""


class ScoreSourcePrecisionInput(BaseModel):
    accepted_sources: list[dict[str, Any]] = Field(default_factory=list)
    expected_sources: list[str] = Field(default_factory=list)


class ScoreSourcePrecisionOutput(BaseModel):
    precision: float = 0.0
    matched: int = 0
    total: int = 0


class ScoreImpactRecallInput(BaseModel):
    usage_matches: list[dict[str, Any]] = Field(default_factory=list)
    expected_matches: list[str] = Field(default_factory=list)


class ScoreImpactRecallOutput(BaseModel):
    recall: float = 0.0
    matched: int = 0
    total: int = 0


class ScorePatchCorrectnessInput(BaseModel):
    changed_files: list[str] = Field(default_factory=list)
    expected_files: list[str] = Field(default_factory=list)


class ScorePatchCorrectnessOutput(BaseModel):
    correctness: float = 0.0
    matched: int = 0
    total: int = 0


class ScoreDependencyDecisionInput(BaseModel):
    decision: str = ""
    expected: str = ""


class ScoreDependencyDecisionOutput(BaseModel):
    correct: bool = False
    details: str = ""


class WriteReportInput(BaseModel):
    report: dict[str, Any] = Field(default_factory=dict)
    output_path: str = "eval_report.json"


class WriteReportOutput(BaseModel):
    written: bool = False
    path: str = ""


# --- Tool Implementations ---


async def load_cases(args: LoadCasesInput) -> LoadCasesOutput:
    """Load eval cases from YAML."""
    from evidiff.evaluators.cases import load_cases as _load_cases
    case_set = _load_cases(args.cases_path)
    return LoadCasesOutput(
        cases=[c.model_dump() for c in case_set.cases],
        total=len(case_set.cases),
    )


async def run_case(args: RunCaseInput) -> RunCaseOutput:
    """Run a single eval case."""
    from evidiff.evaluators.cases import EvalCase
    from evidiff.evaluators.runner import EvalRunner
    from evidiff.runtime.registry import ToolRegistry

    case = EvalCase(id=args.case_id)
    runner = EvalRunner(ToolRegistry())
    result = runner.run_case(case, args.trace)
    return RunCaseOutput(
        case_id=result.case_id,
        passed=result.passed,
        score=result.score,
        details=result.details,
    )


async def score_source_precision(args: ScoreSourcePrecisionInput) -> ScoreSourcePrecisionOutput:
    """Score source precision."""
    matched = 0
    for source in args.accepted_sources:
        for expected in args.expected_sources:
            if expected in source.get("url", "") or expected in source.get("title", ""):
                matched += 1
                break
    precision = matched / len(args.accepted_sources) if args.accepted_sources else 0.0
    return ScoreSourcePrecisionOutput(
        precision=precision,
        matched=matched,
        total=len(args.accepted_sources),
    )


async def score_impact_recall(args: ScoreImpactRecallInput) -> ScoreImpactRecallOutput:
    """Score impact recall."""
    matched = 0
    for match in args.usage_matches:
        for expected in args.expected_matches:
            if expected in match.get("file_path", "") or expected in match.get("symbol", ""):
                matched += 1
                break
    recall = matched / len(args.expected_matches) if args.expected_matches else 0.0
    return ScoreImpactRecallOutput(
        recall=recall,
        matched=matched,
        total=len(args.expected_matches),
    )


async def score_patch_correctness(args: ScorePatchCorrectnessInput) -> ScorePatchCorrectnessOutput:
    """Score patch correctness."""
    matched = 0
    for changed in args.changed_files:
        for expected in args.expected_files:
            if expected in changed:
                matched += 1
                break
    correctness = matched / len(args.expected_files) if args.expected_files else 0.0
    return ScorePatchCorrectnessOutput(
        correctness=correctness,
        matched=matched,
        total=len(args.expected_files),
    )


async def score_dependency_decision(args: ScoreDependencyDecisionInput) -> ScoreDependencyDecisionOutput:
    """Score dependency decision."""
    correct = args.decision == args.expected
    return ScoreDependencyDecisionOutput(
        correct=correct,
        details=f"Got '{args.decision}', expected '{args.expected}'",
    )


async def write_report(args: WriteReportInput) -> WriteReportOutput:
    """Write eval report."""
    import json
    from pathlib import Path
    from evidiff.runtime.paths import require_within

    path = require_within(Path(args.output_path), [Path.cwd()], label="Eval output")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(args.report, indent=2))
    return WriteReportOutput(written=True, path=str(path))


# --- Tool Specs ---


eval_tools: list[ToolSpec] = [
    ToolSpec(
        name="eval.load_cases",
        namespace="eval",
        description="Load eval cases from YAML",
        input_model=LoadCasesInput,
        output_model=LoadCasesOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DOSSIER],
    ).with_impl(load_cases),
    ToolSpec(
        name="eval.run_case",
        namespace="eval",
        description="Run a single eval case",
        input_model=RunCaseInput,
        output_model=RunCaseOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DOSSIER],
    ).with_impl(run_case),
    ToolSpec(
        name="eval.score_source_precision",
        namespace="eval",
        description="Score source precision",
        input_model=ScoreSourcePrecisionInput,
        output_model=ScoreSourcePrecisionOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DOSSIER],
    ).with_impl(score_source_precision),
    ToolSpec(
        name="eval.score_impact_recall",
        namespace="eval",
        description="Score impact recall",
        input_model=ScoreImpactRecallInput,
        output_model=ScoreImpactRecallOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DOSSIER],
    ).with_impl(score_impact_recall),
    ToolSpec(
        name="eval.score_patch_correctness",
        namespace="eval",
        description="Score patch correctness",
        input_model=ScorePatchCorrectnessInput,
        output_model=ScorePatchCorrectnessOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DOSSIER],
    ).with_impl(score_patch_correctness),
    ToolSpec(
        name="eval.score_dependency_decision",
        namespace="eval",
        description="Score dependency decision",
        input_model=ScoreDependencyDecisionInput,
        output_model=ScoreDependencyDecisionOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DOSSIER],
    ).with_impl(score_dependency_decision),
    ToolSpec(
        name="eval.write_report",
        namespace="eval",
        description="Write eval report to file",
        input_model=WriteReportInput,
        output_model=WriteReportOutput,
        side_effect=SideEffect.ARTIFACT_WRITE,
        risk_level=RiskLevel.WRITE,
        visible_in_states=[AgentState.DOSSIER],
    ).with_impl(write_report),
]
