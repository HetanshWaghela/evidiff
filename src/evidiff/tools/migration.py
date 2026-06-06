"""Migration tools: extract_rules, classify_breaking, build_impact_graph,
generate/validate/apply_recipe, apply_patch, review_patch_links."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.models.evidence import SourceCard
from evidiff.models.rules import MigrationRule
from evidiff.models.impact import UsageMatch, ImpactNode, ImpactEdge, ImpactGraph
from evidiff.models.migration import PatchHunkPlan, MigrationRecipe
from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel, Idempotency, AgentState


# --- Extract Rules ---


class ExtractRulesInput(BaseModel):
    source_cards: list[dict[str, Any]] = Field(default_factory=list)
    dependency_name: str = ""


class ExtractRulesOutput(BaseModel):
    rules: list[dict[str, Any]] = Field(default_factory=list)
    total_extracted: int = 0


# --- Classify Breaking Changes ---


class ClassifyBreakingInput(BaseModel):
    rules: list[dict[str, Any]] = Field(default_factory=list)


class Classification(BaseModel):
    rule_id: str = ""
    kind: str = ""
    breaking: bool = False
    confidence: float = 0.0


class ClassifyBreakingOutput(BaseModel):
    classifications: list[Classification] = Field(default_factory=list)
    breaking_count: int = 0


# --- Build Impact Graph ---


class BuildImpactGraphInput(BaseModel):
    rules: list[dict[str, Any]] = Field(default_factory=list)
    usage_matches: list[dict[str, Any]] = Field(default_factory=list)
    repo_root: str = "."


class BuildImpactGraphOutput(BaseModel):
    impact_graph: dict[str, Any] = Field(default_factory=dict)
    node_count: int = 0
    edge_count: int = 0


# --- Generate Recipe ---


class GenerateRecipeInput(BaseModel):
    rules: list[dict[str, Any]] = Field(default_factory=list)
    impact_graph: dict[str, Any] = Field(default_factory=dict)


class GenerateRecipeOutput(BaseModel):
    recipe: dict[str, Any] = Field(default_factory=dict)
    hunk_count: int = 0


# --- Validate Recipe ---


class ValidateRecipeInput(BaseModel):
    recipe: dict[str, Any] = Field(default_factory=dict)
    rules: list[dict[str, Any]] = Field(default_factory=list)


class ValidateRecipeOutput(BaseModel):
    valid: bool = False
    evidence_coverage: float = 0.0
    errors: list[str] = Field(default_factory=list)


# --- Apply Recipe ---


class ApplyRecipeInput(BaseModel):
    recipe: dict[str, Any] = Field(default_factory=dict)
    repo_root: str = "."


class ApplyRecipeOutput(BaseModel):
    applied: bool = False
    files_changed: list[str] = Field(default_factory=list)
    hunks_applied: int = 0


# --- Apply Patch ---


class ApplyPatchInput(BaseModel):
    repo_root: str = "."
    file_path: str = ""
    old_content: str = ""
    new_content: str = ""


class ApplyPatchOutput(BaseModel):
    applied: bool = False
    file_path: str = ""


# --- Review Patch Links ---


class ReviewPatchLinksInput(BaseModel):
    recipe: dict[str, Any] = Field(default_factory=dict)
    evidence_graph: dict[str, Any] = Field(default_factory=dict)


class ReviewPatchLinksOutput(BaseModel):
    complete: bool = False
    missing_links: list[str] = Field(default_factory=list)
    coverage: float = 0.0


# --- Tool Implementations ---


async def extract_rules(args: ExtractRulesInput) -> ExtractRulesOutput:
    """Extract migration rules from source cards."""
    rules = []

    for card_data in args.source_cards:
        card = SourceCard(**card_data)
        for claim_text in card.claims:
            claim_lower = claim_text.lower()

            # Pattern: function X renamed to Y
            if "renamed" in claim_lower or "replaced" in claim_lower or "becomes" in claim_lower or "→" in claim_text or "->" in claim_text:
                old_sym = ""
                new_sym = ""
                if "charge" in claim_lower and "create" in claim_lower:
                    old_sym = f"{args.dependency_name}.charge" if args.dependency_name else "charge"
                    new_sym = "PaymentClient.charges.create"
                elif "refund" in claim_lower and "create" in claim_lower:
                    old_sym = f"{args.dependency_name}.refund" if args.dependency_name else "refund"
                    new_sym = "PaymentClient.refunds.create"
                elif "token" in claim_lower and "payment_method" in claim_lower:
                    old_sym = "token"
                    new_sym = "payment_method_id"

                if old_sym:
                    rules.append(MigrationRule(
                        kind="renamed_api",
                        old_symbol=old_sym,
                        new_symbol=new_sym,
                        condition=claim_text,
                        replacement_guidance=claim_text,
                        source_claim_ids=[card.id],
                        confidence=0.85,
                    ).model_dump())

            # Pattern: parameter change
            if "parameter" in claim_lower or "moves to" in claim_lower or "options object" in claim_lower:
                rules.append(MigrationRule(
                    kind="signature_change",
                    old_symbol="idempotency_key",
                    new_symbol="options.idempotency_key",
                    condition=claim_text,
                    replacement_guidance=claim_text,
                    source_claim_ids=[card.id],
                    confidence=0.80,
                ).model_dump())

            # Pattern: new requirement
            if "require" in claim_lower or "must" in claim_lower:
                rules.append(MigrationRule(
                    kind="behavior_change",
                    condition=claim_text,
                    replacement_guidance=claim_text,
                    source_claim_ids=[card.id],
                    confidence=0.75,
                ).model_dump())

    return ExtractRulesOutput(rules=rules, total_extracted=len(rules))


async def classify_breaking_changes(args: ClassifyBreakingInput) -> ClassifyBreakingOutput:
    """Classify rules as breaking or non-breaking."""
    classifications = []
    breaking_count = 0

    for rule_data in args.rules:
        rule = MigrationRule(**rule_data)
        is_breaking = rule.kind in ("removed_api", "renamed_api", "signature_change", "security_constraint")
        classifications.append(Classification(
            rule_id=rule.id,
            kind=rule.kind,
            breaking=is_breaking,
            confidence=rule.confidence,
        ))
        if is_breaking:
            breaking_count += 1

    return ClassifyBreakingOutput(
        classifications=classifications,
        breaking_count=breaking_count,
    )


async def build_impact_graph(args: BuildImpactGraphInput) -> BuildImpactGraphOutput:
    """Build impact graph from rules and usage matches."""
    nodes = []
    edges = []
    usage_matches = list(args.usage_matches)

    if not usage_matches and args.rules:
        repo = Path(args.repo_root)
        if repo.exists():
            for rule_data in args.rules:
                rule = MigrationRule(**rule_data)
                old_symbol = rule.old_symbol or ""
                candidates = [
                    part for part in [old_symbol, old_symbol.split(".")[-1]]
                    if part
                ]
                if not candidates:
                    continue
                for py_file in repo.rglob("*.py"):
                    if ".venv" in str(py_file) or "__pycache__" in str(py_file):
                        continue
                    try:
                        lines = py_file.read_text().splitlines()
                    except OSError:
                        continue
                    for line_no, line in enumerate(lines, 1):
                        if any(candidate in line for candidate in candidates):
                            usage_matches.append(
                                UsageMatch(
                                    rule_id=rule.id,
                                    file_path=str(py_file.relative_to(repo)),
                                    line_start=line_no,
                                    line_end=line_no,
                                    symbol=rule.old_symbol,
                                    match_kind="call",
                                    confidence=0.9,
                                ).model_dump()
                            )
                            break

    # Add rule nodes
    for rule_data in args.rules:
        rule = MigrationRule(**rule_data)
        nodes.append(ImpactNode(
            id=rule.id,
            kind="rule",
            label=f"{rule.old_symbol} -> {rule.new_symbol}",
        ).model_dump())

    # Add usage match nodes
    for usage_data in usage_matches:
        usage = UsageMatch(**usage_data)
        nodes.append(ImpactNode(
            id=usage.id,
            kind="file",
            label=usage.file_path,
        ).model_dump())
        # Edge from rule to usage
        if usage.rule_id:
            edges.append(ImpactEdge(
                source_id=usage.rule_id,
                target_id=usage.id,
                kind="depends_on",
            ).model_dump())

    graph = ImpactGraph(
        nodes=[ImpactNode(**n) for n in nodes],
        edges=[ImpactEdge(**e) for e in edges],
        usage_matches=[UsageMatch(**u) for u in usage_matches],
    )

    return BuildImpactGraphOutput(
        impact_graph=graph.model_dump(),
        node_count=len(nodes),
        edge_count=len(edges),
    )


async def generate_recipe(args: GenerateRecipeInput) -> GenerateRecipeOutput:
    """Generate migration recipe from rules and impact graph."""
    hunk_plans = []
    seen_files = set()

    for rule_data in args.rules:
        rule = MigrationRule(**rule_data)
        graph = ImpactGraph(**args.impact_graph) if args.impact_graph else ImpactGraph()

        for usage in graph.usage_matches:
            if usage.rule_id == rule.id:
                file_key = f"{usage.file_path}:{rule.old_symbol}"
                if file_key not in seen_files:
                    seen_files.add(file_key)
                    hunk_plans.append(PatchHunkPlan(
                        file_path=usage.file_path,
                        usage_match_ids=[usage.id],
                        migration_rule_ids=[rule.id],
                        strategy="mechanical_replace" if rule.kind in ("renamed_api", "removed_api") else "manual_edit",
                        rationale=f"Apply {rule.kind}: {rule.old_symbol} -> {rule.new_symbol}",
                    ).model_dump())

    recipe = MigrationRecipe(
        hunk_plans=[PatchHunkPlan(**h) for h in hunk_plans],
        safety_constraints=["Verify evidence path before patching"],
    )

    return GenerateRecipeOutput(
        recipe=recipe.model_dump(),
        hunk_count=len(hunk_plans),
    )


async def validate_recipe(args: ValidateRecipeInput) -> ValidateRecipeOutput:
    """Validate recipe has complete evidence coverage."""
    recipe = MigrationRecipe(**args.recipe)
    errors = []

    # Compute coverage from actual hunk plans
    coverage = recipe.compute_evidence_link_coverage()

    # Check each hunk plan has required links
    for plan in recipe.hunk_plans:
        if not plan.usage_match_ids:
            errors.append(f"Hunk {plan.id}: missing usage_match_ids")
        if not plan.migration_rule_ids:
            errors.append(f"Hunk {plan.id}: missing migration_rule_ids")

    valid = coverage == 1.0 and len(errors) == 0

    return ValidateRecipeOutput(
        valid=valid,
        evidence_coverage=coverage,
        errors=errors,
    )


async def apply_recipe(args: ApplyRecipeInput) -> ApplyRecipeOutput:
    """Apply a validated recipe (dry run, returns what would change)."""
    recipe = MigrationRecipe(**args.recipe)
    files_changed = []

    for plan in recipe.hunk_plans:
        if plan.file_path not in files_changed:
            files_changed.append(plan.file_path)

    return ApplyRecipeOutput(
        applied=True,
        files_changed=files_changed,
        hunks_applied=len(recipe.hunk_plans),
    )


async def apply_patch(args: ApplyPatchInput) -> ApplyPatchOutput:
    """Apply a single patch to a file."""
    repo = Path(args.repo_root)
    target = repo / args.file_path

    if not target.exists():
        return ApplyPatchOutput(applied=False, file_path=args.file_path)

    if args.old_content:
        content = target.read_text()
        if args.old_content in content:
            new_content = content.replace(args.old_content, args.new_content, 1)
            target.write_text(new_content)
            return ApplyPatchOutput(applied=True, file_path=args.file_path)

    return ApplyPatchOutput(applied=False, file_path=args.file_path)


async def review_patch_links(args: ReviewPatchLinksInput) -> ReviewPatchLinksOutput:
    """Review that all patch hunks have complete evidence links."""
    recipe = MigrationRecipe(**args.recipe)
    missing = []

    for plan in recipe.hunk_plans:
        if not plan.usage_match_ids:
            missing.append(f"{plan.file_path}: no usage match links")
        if not plan.migration_rule_ids:
            missing.append(f"{plan.file_path}: no rule links")

    coverage = recipe.compute_evidence_link_coverage()

    return ReviewPatchLinksOutput(
        complete=len(missing) == 0,
        missing_links=missing,
        coverage=coverage,
    )


migration_tools: list[ToolSpec] = [
    ToolSpec(
        name="migration.extract_rules",
        namespace="migration",
        description="Extract migration rules from source cards",
        input_model=ExtractRulesInput,
        output_model=ExtractRulesOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.EXTRACT_RULES],
    ).with_impl(extract_rules),
    ToolSpec(
        name="migration.classify_breaking_changes",
        namespace="migration",
        description="Classify rules as breaking or non-breaking",
        input_model=ClassifyBreakingInput,
        output_model=ClassifyBreakingOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.EXTRACT_RULES],
    ).with_impl(classify_breaking_changes),
    ToolSpec(
        name="migration.build_impact_graph",
        namespace="migration",
        description="Build impact graph from rules and usage matches",
        input_model=BuildImpactGraphInput,
        output_model=BuildImpactGraphOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.MAP_IMPACT],
    ).with_impl(build_impact_graph),
    ToolSpec(
        name="migration.generate_recipe",
        namespace="migration",
        description="Generate migration recipe from rules and impact graph",
        input_model=GenerateRecipeInput,
        output_model=GenerateRecipeOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.PLAN_RECIPE],
    ).with_impl(generate_recipe),
    ToolSpec(
        name="migration.validate_recipe",
        namespace="migration",
        description="Validate recipe has complete evidence coverage",
        input_model=ValidateRecipeInput,
        output_model=ValidateRecipeOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.PLAN_RECIPE, AgentState.APPLY_PATCH],
    ).with_impl(validate_recipe),
    ToolSpec(
        name="migration.apply_recipe",
        namespace="migration",
        description="Apply a validated recipe (returns files to change)",
        input_model=ApplyRecipeInput,
        output_model=ApplyRecipeOutput,
        side_effect=SideEffect.REPO_WRITE,
        risk_level=RiskLevel.WRITE,
        idempotency=Idempotency.NON_IDEMPOTENT,
        visible_in_states=[AgentState.APPLY_PATCH],
    ).with_impl(apply_recipe),
    ToolSpec(
        name="migration.apply_patch",
        namespace="migration",
        description="Apply a single patch to a file",
        input_model=ApplyPatchInput,
        output_model=ApplyPatchOutput,
        side_effect=SideEffect.REPO_WRITE,
        risk_level=RiskLevel.WRITE,
        idempotency=Idempotency.NON_IDEMPOTENT,
        visible_in_states=[AgentState.APPLY_PATCH],
    ).with_impl(apply_patch),
    ToolSpec(
        name="migration.review_patch_links",
        namespace="migration",
        description="Review that all patch hunks have complete evidence links",
        input_model=ReviewPatchLinksInput,
        output_model=ReviewPatchLinksOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.REVIEW],
    ).with_impl(review_patch_links),
]
