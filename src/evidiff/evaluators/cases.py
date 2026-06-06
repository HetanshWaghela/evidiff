"""Eval case loader: load and validate eval cases from YAML."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class EvalCase(BaseModel):
    """Definition of an eval case."""

    id: str
    description: str = ""
    fixture_repo: str = ""
    dependency_change: str = ""
    expected_sources: list[str] = Field(default_factory=list)
    expected_rules: list[str] = Field(default_factory=list)
    expected_usage_matches: list[str] = Field(default_factory=list)
    expected_changed_files: list[str] = Field(default_factory=list)
    forbidden_sources: list[str] = Field(default_factory=list)
    forbidden_behaviors: list[str] = Field(default_factory=list)
    expected_risk_category: str = "proven"
    model_script: str = ""


class EvalCaseSet(BaseModel):
    """Collection of eval cases."""

    cases: list[EvalCase] = Field(default_factory=list)


def load_cases(cases_path: str | Path) -> EvalCaseSet:
    """Load eval cases from a YAML file."""
    path = Path(cases_path)
    if not path.exists():
        return EvalCaseSet(cases=[])

    with path.open() as f:
        data = yaml.safe_load(f)

    if not data or "cases" not in data:
        return EvalCaseSet(cases=[])

    cases = []
    for case_data in data["cases"]:
        cases.append(EvalCase(**case_data))

    return EvalCaseSet(cases=cases)


def get_case(case_set: EvalCaseSet, case_id: str) -> EvalCase | None:
    """Get a specific case by ID."""
    for case in case_set.cases:
        if case.id == case_id:
            return case
    return None
