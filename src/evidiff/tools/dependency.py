"""Dependency tools: read_manifest, read_lockfile, locate_dependency, check_advisory, decision_score."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel, AgentState


# --- Input/Output Models ---


class ReadManifestInput(BaseModel):
    repo_root: str = "."
    manifest_name: str = "requirements.txt"


class DependencyInfo(BaseModel):
    name: str
    version_spec: str
    line: str


class ReadManifestOutput(BaseModel):
    found: bool = False
    manifest_path: str = ""
    dependencies: list[DependencyInfo] = Field(default_factory=list)
    raw_content: str = ""


class ReadLockfileInput(BaseModel):
    repo_root: str = "."
    lockfile_name: str = ""


class ReadLockfileOutput(BaseModel):
    found: bool = False
    lockfile_path: str = ""
    raw_content: str = ""


class LocateDependencyInput(BaseModel):
    repo_root: str = "."
    dep_name: str = ""


class LocateDependencyOutput(BaseModel):
    found: bool = False
    locations: list[dict[str, Any]] = Field(default_factory=list)


# --- Tool Implementations ---


async def read_manifest(args: ReadManifestInput) -> ReadManifestOutput:
    """Read dependency manifest (requirements.txt, pyproject.toml, etc.)."""
    repo = Path(args.repo_root)
    manifest = repo / args.manifest_name

    if not manifest.exists():
        return ReadManifestOutput(found=False)

    raw = manifest.read_text()
    deps = []

    if args.manifest_name == "requirements.txt":
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("-"):
                continue
            if "==" in line:
                name, ver = line.split("==", 1)
            elif ">=" in line:
                name, ver = line.split(">=", 1)
            elif "<=" in line:
                name, ver = line.split("<=", 1)
            elif "~=" in line:
                name, ver = line.split("~=", 1)
            elif "!=" in line:
                name, ver = line.split("!=", 1)
            else:
                name, ver = line, "*"
            deps.append(DependencyInfo(name=name.strip(), version_spec=ver.strip(), line=line))

    elif args.manifest_name == "pyproject.toml":
        # Simple parsing for [project.dependencies]
        in_deps = False
        for line in raw.splitlines():
            stripped = line.strip()
            if stripped.startswith("[project.dependencies]") or stripped == "dependencies = [":
                in_deps = True
                continue
            if in_deps:
                if stripped == "]":
                    break
                cleaned = stripped.strip('",')
                if cleaned:
                    if ">=" in cleaned:
                        name, ver = cleaned.split(">=", 1)
                    elif "==" in cleaned:
                        name, ver = cleaned.split("==", 1)
                    else:
                        name, ver = cleaned, "*"
                    deps.append(DependencyInfo(name=name.strip(), version_spec=ver.strip(), line=cleaned))

    return ReadManifestOutput(
        found=True,
        manifest_path=str(manifest),
        dependencies=deps,
        raw_content=raw,
    )


async def read_lockfile(args: ReadLockfileInput) -> ReadLockfileOutput:
    """Read lockfile if it exists."""
    repo = Path(args.repo_root)

    candidates = [args.lockfile_name] if args.lockfile_name else [
        "requirements.lock", "requirements.txt.lock",
        "poetry.lock", "Pipfile.lock", "uv.lock",
    ]

    for name in candidates:
        lockfile = repo / name
        if lockfile.exists():
            return ReadLockfileOutput(
                found=True,
                lockfile_path=str(lockfile),
                raw_content=lockfile.read_text(),
            )

    return ReadLockfileOutput(found=False)


async def locate_dependency(args: LocateDependencyInput) -> LocateDependencyOutput:
    """Locate where a dependency is used in the repo."""
    repo = Path(args.repo_root)
    locations = []

    if not repo.exists():
        return LocateDependencyOutput(found=False)

    for py_file in repo.rglob("*.py"):
        if ".venv" in str(py_file) or "__pycache__" in str(py_file):
            continue
        try:
            content = py_file.read_text()
        except Exception:
            continue
        for i, line in enumerate(content.splitlines(), 1):
            if args.dep_name in line:
                locations.append({
                    "file": str(py_file.relative_to(repo)),
                    "line": i,
                    "content": line.strip(),
                })

    return LocateDependencyOutput(
        found=len(locations) > 0,
        locations=locations,
    )


# --- Tool Specs ---


dependency_tools: list[ToolSpec] = [
    ToolSpec(
        name="dependency.read_manifest",
        namespace="dependency",
        description="Read dependency manifest (requirements.txt, pyproject.toml)",
        input_model=ReadManifestInput,
        output_model=ReadManifestOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DISCOVER_REPO, AgentState.MAP_IMPACT],
    ).with_impl(read_manifest),
    ToolSpec(
        name="dependency.read_lockfile",
        namespace="dependency",
        description="Read lockfile if present",
        input_model=ReadLockfileInput,
        output_model=ReadLockfileOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DISCOVER_REPO],
    ).with_impl(read_lockfile),
    ToolSpec(
        name="dependency.locate_dependency",
        namespace="dependency",
        description="Find where a dependency is used in the repo",
        input_model=LocateDependencyInput,
        output_model=LocateDependencyOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DISCOVER_REPO, AgentState.MAP_IMPACT],
    ).with_impl(locate_dependency),
]


# --- check_advisory ---


class CheckAdvisoryInput(BaseModel):
    corpus_dir: str = ""
    dep_name: str = ""
    current_version: str = ""


class AdvisoryInfo(BaseModel):
    advisory_id: str = ""
    severity: str = ""
    title: str = ""
    affected_versions: list[str] = Field(default_factory=list)
    fixed_in: str = ""
    description: str = ""
    references: list[str] = Field(default_factory=list)


class CheckAdvisoryOutput(BaseModel):
    found: bool = False
    advisories: list[dict[str, Any]] = Field(default_factory=list)
    highest_severity: str = ""
    upgrade_recommended: str = ""
    source: str = ""


_SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1, "informational": 0}


async def check_advisory(args: CheckAdvisoryInput) -> CheckAdvisoryOutput:
    """Check for known security advisories affecting a dependency.

    Reads advisory.json from the corpus directory. When corpus_dir is empty
    or no advisory exists, returns found=False. Network is never required;
    advisory data comes from the local fixture corpus.
    """
    if not args.corpus_dir:
        return CheckAdvisoryOutput()

    corpus = Path(args.corpus_dir)
    advisory_file = corpus / "advisory.json"
    if not advisory_file.exists():
        return CheckAdvisoryOutput()

    try:
        data = json.loads(advisory_file.read_text())
    except (json.JSONDecodeError, OSError):
        return CheckAdvisoryOutput()

    advisory = AdvisoryInfo(
        advisory_id=data.get("advisory_id", ""),
        severity=data.get("severity", ""),
        title=data.get("title", ""),
        affected_versions=data.get("affected_versions", []),
        fixed_in=data.get("fixed_in", ""),
        description=data.get("description", ""),
        references=data.get("references", []),
    )

    severity = advisory.severity.lower()
    return CheckAdvisoryOutput(
        found=True,
        advisories=[advisory.model_dump()],
        highest_severity=severity,
        upgrade_recommended=advisory.fixed_in,
        source=str(advisory_file),
    )


# --- decision_score ---


class DecisionScoreInput(BaseModel):
    source_cards: list[dict[str, Any]] = Field(default_factory=list)
    migration_rules: list[dict[str, Any]] = Field(default_factory=list)
    impact_graph: dict[str, Any] = Field(default_factory=dict)
    verification_report: dict[str, Any] = Field(default_factory=dict)
    advisory: dict[str, Any] = Field(default_factory=dict)
    evidence_graph: dict[str, Any] = Field(default_factory=dict)


class RiskFactor(BaseModel):
    name: str
    score: float
    weight: float
    reason: str


class DecisionScoreOutput(BaseModel):
    overall_score: float = 0.0
    risk_level: str = ""
    factors: list[dict[str, Any]] = Field(default_factory=list)
    recommendation: str = ""
    provenance: dict[str, Any] = Field(default_factory=dict)


async def decision_score(args: DecisionScoreInput) -> DecisionScoreOutput:
    """Compute a composable migration risk score from structured tool outputs.

    Consumes outputs from source extraction, rule extraction, impact analysis,
    verification, advisory check, and evidence graph building. Each factor
    is independently scored and weighted, preserving provenance of every input.
    """
    factors: list[RiskFactor] = []

    # Factor 1: Source quality
    accepted = [c for c in args.source_cards if c.get("accepted", True)]
    avg_authority = (
        sum(c.get("authority_score", 0) for c in accepted) / len(accepted)
        if accepted else 0
    )
    source_score = min(avg_authority, 1.0)
    factors.append(RiskFactor(
        name="source_quality",
        score=round(source_score, 3),
        weight=0.20,
        reason=f"{len(accepted)} accepted sources, avg authority {avg_authority:.2f}",
    ))

    # Factor 2: Rule confidence
    rules = args.migration_rules
    high_conf = [r for r in rules if r.get("confidence", 0) >= 0.8]
    rule_score = len(high_conf) / len(rules) if rules else 0
    factors.append(RiskFactor(
        name="rule_confidence",
        score=round(rule_score, 3),
        weight=0.20,
        reason=f"{len(high_conf)}/{len(rules)} rules above 0.8 confidence",
    ))

    # Factor 3: Impact completeness
    impact = args.impact_graph
    usage_matches = impact.get("usage_matches", [])
    impact_score = min(len(usage_matches) / 3, 1.0) if usage_matches else 0
    factors.append(RiskFactor(
        name="impact_completeness",
        score=round(impact_score, 3),
        weight=0.15,
        reason=f"{len(usage_matches)} usage matches identified",
    ))

    # Factor 4: Verification status
    verification = args.verification_report
    tests_passed = verification.get("passed", False)
    has_results = bool(verification.get("results"))
    verify_score = 1.0 if (tests_passed and has_results) else 0.5 if has_results else 0.0
    factors.append(RiskFactor(
        name="verification_status",
        score=round(verify_score, 3),
        weight=0.25,
        reason="tests passed" if tests_passed else "tests not passed or no results",
    ))

    # Factor 5: Advisory severity
    advisory = args.advisory
    severity = advisory.get("highest_severity", "").lower()
    advisory_score = 1.0 - (_SEVERITY_RANK.get(severity, 0) / 4) if severity else 0.8
    factors.append(RiskFactor(
        name="advisory_risk",
        score=round(advisory_score, 3),
        weight=0.10,
        reason=f"severity: {severity or 'none'}",
    ))

    # Factor 6: Evidence graph completeness
    evidence = args.evidence_graph
    coverage = evidence.get("coverage", 0)
    evidence_score = coverage
    factors.append(RiskFactor(
        name="evidence_completeness",
        score=round(evidence_score, 3),
        weight=0.10,
        reason=f"evidence coverage: {coverage:.2f}",
    ))

    overall = sum(f.score * f.weight for f in factors)
    overall = round(overall, 3)

    if overall >= 0.8:
        level = "proven"
        rec = "proceed_with_patch"
    elif overall >= 0.6:
        level = "evidence_backed"
        rec = "proceed_with_caution"
    elif overall >= 0.4:
        level = "partial_evidence"
        rec = "gather_more_evidence"
    else:
        level = "unproven"
        rec = "do_not_patch"

    return DecisionScoreOutput(
        overall_score=overall,
        risk_level=level,
        factors=[f.model_dump() for f in factors],
        recommendation=rec,
        provenance={
            "source_card_count": len(args.source_cards),
            "rule_count": len(args.migration_rules),
            "has_impact_graph": bool(args.impact_graph),
            "has_verification": bool(args.verification_report),
            "has_advisory": bool(args.advisory),
            "has_evidence_graph": bool(args.evidence_graph),
        },
    )


# Add new tools to the list
dependency_tools.extend([
    ToolSpec(
        name="dependency.check_advisory",
        namespace="dependency",
        description="Check for known security advisories affecting a dependency",
        input_model=CheckAdvisoryInput,
        output_model=CheckAdvisoryOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DISCOVER_REPO, AgentState.RESEARCH_UPSTREAM],
    ).with_impl(check_advisory),
    ToolSpec(
        name="dependency.decision_score",
        namespace="dependency",
        description="Compute composable migration risk score from structured tool outputs",
        input_model=DecisionScoreInput,
        output_model=DecisionScoreOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.DOSSIER, AgentState.REVIEW],
        composes_with=[
            "research.extract_source_cards",
            "migration.extract_rules",
            "migration.build_impact_graph",
            "tests.build_verification_report",
            "dependency.check_advisory",
            "report.build_evidence_graph",
        ],
    ).with_impl(decision_score),
])
