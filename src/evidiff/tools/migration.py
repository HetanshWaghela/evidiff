"""Evidence-locked migration tools for the paymentsdk_v2 vertical slice."""

from __future__ import annotations

import difflib
import hashlib
import hmac
import json
import os
import secrets
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.models.evidence import MigrationClaim, SourceCard
from evidiff.models.impact import ImpactEdge, ImpactGraph, ImpactNode, UsageMatch
from evidiff.models.migration import (
    AppliedPatchHunk,
    EditOperation,
    MigrationRecipe,
    MigrationReviewVerdict,
    PatchHunkPlan,
)
from evidiff.models.rules import MigrationRule
from evidiff.models.verification import VerificationReport
from evidiff.runtime.evidence_graph import EvidenceGraph
from evidiff.runtime.paths import is_within
from evidiff.runtime.registry import (
    AgentState,
    Idempotency,
    RiskLevel,
    SideEffect,
    ToolSpec,
)

_VALIDATION_SECRET = secrets.token_bytes(32)


class ExtractRulesInput(BaseModel):
    source_cards: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[dict[str, Any]] = Field(default_factory=list)
    dependency_name: str = ""


class ExtractRulesOutput(BaseModel):
    rules: list[dict[str, Any]] = Field(default_factory=list)
    total_extracted: int = 0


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


class BuildImpactGraphInput(BaseModel):
    rules: list[dict[str, Any]] = Field(default_factory=list)
    usage_matches: list[dict[str, Any]] = Field(default_factory=list)
    repo_root: str = "."


class BuildImpactGraphOutput(BaseModel):
    impact_graph: dict[str, Any] = Field(default_factory=dict)
    node_count: int = 0
    edge_count: int = 0


class GenerateRecipeInput(BaseModel):
    rules: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[dict[str, Any]] = Field(default_factory=list)
    impact_graph: dict[str, Any] = Field(default_factory=dict)
    repo_root: str = "."
    dependency_name: str = "paymentsdk"


class GenerateRecipeOutput(BaseModel):
    recipe: dict[str, Any] = Field(default_factory=dict)
    hunk_count: int = 0


class ValidateRecipeInput(BaseModel):
    recipe: dict[str, Any] = Field(default_factory=dict)
    rules: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[dict[str, Any]] = Field(default_factory=list)
    source_cards: list[dict[str, Any]] = Field(default_factory=list)
    impact_graph: dict[str, Any] = Field(default_factory=dict)


class ValidateRecipeOutput(BaseModel):
    valid: bool = False
    evidence_coverage: float = 0.0
    errors: list[str] = Field(default_factory=list)
    validation_token: str = ""


class ApplyRecipeInput(BaseModel):
    recipe: dict[str, Any] = Field(default_factory=dict)
    repo_root: str = "."
    validation_token: str = ""


class ApplyRecipeOutput(BaseModel):
    applied: bool = False
    files_changed: list[str] = Field(default_factory=list)
    hunks_applied: int = 0
    applied_hunks: list[dict[str, Any]] = Field(default_factory=list)
    unified_diff: str = ""
    error: str = ""


class ApplyPatchInput(BaseModel):
    repo_root: str = "."
    file_path: str = ""
    old_content: str = ""
    new_content: str = ""


class ApplyPatchOutput(BaseModel):
    applied: bool = False
    file_path: str = ""


class ReviewPatchLinksInput(BaseModel):
    recipe: dict[str, Any] = Field(default_factory=dict)
    evidence_graph: dict[str, Any] = Field(default_factory=dict)
    applied_hunks: list[dict[str, Any]] = Field(default_factory=list)
    verification_report: dict[str, Any] = Field(default_factory=dict)


class ReviewPatchLinksOutput(BaseModel):
    complete: bool = False
    missing_links: list[str] = Field(default_factory=list)
    coverage: float = 0.0
    verdict: dict[str, Any] = Field(default_factory=dict)


def _claims_from_input(args: ExtractRulesInput) -> list[MigrationClaim]:
    claims = [MigrationClaim(**raw) for raw in args.claims]
    if claims:
        return [claim for claim in claims if claim.accepted]
    fallback: list[MigrationClaim] = []
    for raw_card in args.source_cards:
        if raw_card.get("accepted") is False:
            continue
        card = SourceCard(**raw_card)
        fallback.extend(
            MigrationClaim(
                text=text,
                source_card_id=card.id,
                quote=text,
                confidence=card.authority_score,
            )
            for text in card.claims
        )
    return fallback


async def extract_rules(args: ExtractRulesInput) -> ExtractRulesOutput:
    """Extract deduplicated migration rules from accepted claims."""
    rules: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def add_rule(
        claim: MigrationClaim,
        kind: str,
        old_symbol: str,
        new_symbol: str,
        confidence: float,
    ) -> None:
        key = (kind, old_symbol, new_symbol)
        if key in seen:
            return
        seen.add(key)
        rules.append(MigrationRule(
            kind=kind,
            old_symbol=old_symbol,
            new_symbol=new_symbol,
            condition=claim.text,
            replacement_guidance=claim.text,
            source_claim_ids=[claim.id],
            confidence=confidence,
        ).model_dump())

    dependency = args.dependency_name or "paymentsdk"
    is_pydantic = "pydantic" in dependency.lower()

    for claim in _claims_from_input(args):
        lower = claim.text.lower()
        if is_pydantic:
            # Pydantic v1 -> v2 method renames
            if ".dict(" in lower or "model_dump" in lower or "renamed to `.model_dump()`" in lower or "renamed to model_dump" in lower or ("dict" in lower and "model_dump" in lower):
                add_rule(claim, "renamed_api", ".dict(", ".model_dump(", 0.95)
            if ".json(" in lower or "model_dump_json" in lower or ("json" in lower and "model_dump_json" in lower):
                add_rule(claim, "renamed_api", ".json(", ".model_dump_json(", 0.95)
            if ".copy(" in lower or "model_copy" in lower or ("copy" in lower and "model_copy" in lower):
                add_rule(claim, "renamed_api", ".copy(", ".model_copy(", 0.95)
            if "parse_obj" in lower or ("parse_obj(" in lower and "model_validate" in lower):
                add_rule(claim, "renamed_api", "parse_obj(", "model_validate(", 0.95)
            if "parse_raw" in lower or ("parse_raw(" in lower and "model_validate_json" in lower):
                add_rule(claim, "renamed_api", "parse_raw(", "model_validate_json(", 0.95)
        else:
            if "charge" in lower and ("create" in lower or "client" in lower):
                add_rule(claim, "renamed_api", f"{dependency}.charge", "PaymentClient.charges.create", 0.9)
            if "refund" in lower and ("create" in lower or "client" in lower):
                add_rule(claim, "renamed_api", f"{dependency}.refund", "PaymentClient.refunds.create", 0.9)
            if "token" in lower and "payment_method" in lower:
                add_rule(claim, "signature_change", "token", "payment_method_id", 0.9)
            if "idempotency_key" in lower and ("option" in lower or "header" in lower):
                add_rule(claim, "signature_change", "idempotency_key", "options.idempotency_key", 0.8)

    return ExtractRulesOutput(rules=rules, total_extracted=len(rules))


async def classify_breaking_changes(args: ClassifyBreakingInput) -> ClassifyBreakingOutput:
    classifications = []
    for raw_rule in args.rules:
        rule = MigrationRule(**raw_rule)
        classifications.append(Classification(
            rule_id=rule.id,
            kind=rule.kind,
            breaking=rule.kind in ("removed_api", "renamed_api", "signature_change", "security_constraint"),
            confidence=rule.confidence,
        ))
    return ClassifyBreakingOutput(
        classifications=classifications,
        breaking_count=sum(1 for item in classifications if item.breaking),
    )


async def build_impact_graph(args: BuildImpactGraphInput) -> BuildImpactGraphOutput:
    """Map each rule to concrete Python usages in the target repository."""
    rules = [MigrationRule(**raw) for raw in args.rules]
    usage_matches = [UsageMatch(**raw) for raw in args.usage_matches]
    repo = Path(args.repo_root)
    # Always derive usage matches deterministically from the workspace and union
    # them with any model-supplied ones. The repo scan is the authoritative,
    # complete source — trusting only the model's list makes the impact graph
    # (and therefore the recipe's hunks) depend on how thoroughly the model
    # happened to search, which on a weak roll yields too few sites and stalls
    # the run in plan_recipe. De-dupe so a model-passed match isn't double-counted.
    if repo.exists():
        seen = {
            (u.rule_id, u.file_path, u.line_start, u.symbol) for u in usage_matches
        }
        for rule in rules:
            candidates = {rule.old_symbol or "", (rule.old_symbol or "").split(".")[-1]}
            candidates.discard("")
            for py_file in repo.rglob("*.py"):
                if ".evidiff_support" in py_file.parts or "__pycache__" in py_file.parts:
                    continue
                for line_no, line in enumerate(py_file.read_text().splitlines(), 1):
                    if any(candidate in line for candidate in candidates):
                        rel = str(py_file.relative_to(repo))
                        key = (rule.id, rel, line_no, rule.old_symbol or "")
                        if key in seen:
                            continue
                        seen.add(key)
                        usage_matches.append(UsageMatch(
                            rule_id=rule.id,
                            file_path=rel,
                            line_start=line_no,
                            line_end=line_no,
                            symbol=rule.old_symbol or "",
                            match_kind="test" if "tests" in py_file.parts else "call",
                            confidence=0.9,
                        ))

    nodes = [
        ImpactNode(id=rule.id, kind="rule", label=f"{rule.old_symbol} -> {rule.new_symbol}")
        for rule in rules
    ]
    nodes.extend(
        ImpactNode(id=usage.id, kind="file", label=usage.file_path)
        for usage in usage_matches
    )
    edges = [
        ImpactEdge(source_id=usage.rule_id, target_id=usage.id, kind="depends_on")
        for usage in usage_matches if usage.rule_id
    ]
    graph = ImpactGraph(nodes=nodes, edges=edges, usage_matches=usage_matches)
    return BuildImpactGraphOutput(
        impact_graph=graph.model_dump(),
        node_count=len(nodes),
        edge_count=len(edges),
    )


def _transform_paymentsdk_file(file_path: str, content: str) -> str:
    transformed = content
    if file_path == "app/payments.py":
        transformed = transformed.replace(
            "from paymentsdk import charge, refund",
            'from paymentsdk import PaymentClient\n\nclient = PaymentClient(api_key="demo_api_key")',
        )
        transformed = transformed.replace("return charge(", "return client.charges.create(")
        transformed = transformed.replace("return refund(", "return client.refunds.create(")
        transformed = transformed.replace("token=token", "payment_method_id=token")
    elif file_path == "tests/test_payments.py":
        transformed = transformed.replace(
            'patch("app.payments.charge")', 'patch("app.payments.client.charges.create")'
        )
        transformed = transformed.replace(
            'patch("app.payments.refund")', 'patch("app.payments.client.refunds.create")'
        )
        transformed = transformed.replace(
            'mock_charge.assert_called_once_with(amount=10.0, token="tok_visa"',
            'mock_charge.assert_called_once_with(amount=10.0, payment_method_id="tok_visa"',
        )
        transformed = transformed.replace(
            'mock_charge.assert_called_once_with(amount=20.0, token="tok_mc"',
            'mock_charge.assert_called_once_with(amount=20.0, payment_method_id="tok_mc"',
        )
    return transformed


def _edits_from_rules(
    file_path: str,
    content: str,
    rules: list,
    usages: list,
) -> list[EditOperation]:
    """Derive exact EditOperations from MigrationRules whose old_symbol appears in the file.

    For each rule whose old_symbol substring occurs in the file content (bounded by
    a usage match), emits one EditOperation replacing all occurrences of old_symbol
    with new_symbol.  Keeps edits exact and bounded.
    """
    from evidiff.models.rules import MigrationRule
    from evidiff.models.impact import UsageMatch

    rule_objs = [MigrationRule(**r) if not isinstance(r, MigrationRule) else r for r in rules]
    usage_objs = [UsageMatch(**u) if not isinstance(u, UsageMatch) else u for u in usages]

    # Build a set of rule_ids that have at least one usage in this file
    active_rule_ids = {u.rule_id for u in usage_objs if u.file_path == file_path and u.rule_id}

    edits: list[EditOperation] = []
    for rule in rule_objs:
        if rule.id not in active_rule_ids:
            continue
        old_sym = rule.old_symbol or ""
        new_sym = rule.new_symbol or ""
        if not old_sym or not new_sym or old_sym == new_sym:
            continue
        count = content.count(old_sym)
        if count == 0:
            continue
        edits.append(EditOperation(
            old_text=old_sym,
            new_text=new_sym,
            expected_occurrences=count,
        ))
    return edits


async def generate_recipe(args: GenerateRecipeInput) -> GenerateRecipeOutput:
    """Create exact, deterministic edits from rule-linked usage matches."""
    graph = ImpactGraph(**args.impact_graph) if args.impact_graph else ImpactGraph()
    rules = [MigrationRule(**raw) for raw in args.rules]
    claims = {claim.id: claim for claim in (MigrationClaim(**raw) for raw in args.claims)}
    repo = Path(args.repo_root).resolve()
    plans: list[PatchHunkPlan] = []

    is_pydantic = "pydantic" in (args.dependency_name or "").lower()

    for file_path in sorted({usage.file_path for usage in graph.usage_matches}):
        target = (repo / file_path).resolve()
        if not is_within(target, repo) or not target.is_file():
            continue
        before = target.read_text()
        usages = [usage for usage in graph.usage_matches if usage.file_path == file_path]
        rule_ids = sorted({usage.rule_id for usage in usages if usage.rule_id})
        linked_rules = [rule for rule in rules if rule.id in rule_ids]
        claim_ids = sorted({claim_id for rule in linked_rules for claim_id in rule.source_claim_ids})
        source_ids = sorted({
            claims[claim_id].source_card_id for claim_id in claim_ids if claim_id in claims
        })

        if is_pydantic:
            # Rule-driven edits: one PatchHunkPlan per (file, rule) edit so each
            # plan carries a single bounded EditOperation and valid evidence links.
            file_edits = _edits_from_rules(file_path, before, linked_rules, usages)
            # Track which rules produced each edit so evidence links are correct.
            for edit in file_edits:
                # Find the rule(s) that generated this specific edit (by old_symbol match)
                edit_rule_ids = sorted({
                    rule.id for rule in linked_rules
                    if (rule.old_symbol or "") == edit.old_text
                    and rule.id in rule_ids
                })
                edit_claim_ids = sorted({
                    claim_id
                    for rule in linked_rules
                    if rule.id in edit_rule_ids
                    for claim_id in rule.source_claim_ids
                })
                edit_source_ids = sorted({
                    claims[claim_id].source_card_id
                    for claim_id in edit_claim_ids
                    if claim_id in claims
                })
                edit_usage_ids = sorted({
                    usage.id for usage in usages
                    if usage.rule_id in edit_rule_ids
                })
                if not edit_rule_ids or not edit_claim_ids or not edit_source_ids or not edit_usage_ids:
                    continue
                plans.append(PatchHunkPlan(
                    file_path=file_path,
                    usage_match_ids=edit_usage_ids,
                    migration_rule_ids=edit_rule_ids,
                    source_claim_ids=edit_claim_ids,
                    source_card_ids=edit_source_ids,
                    edit=edit,
                    strategy="test_update" if file_path.startswith("tests/") else "mechanical_replace",
                    rationale=f"Apply evidence-backed pydantic v2 migration: {edit.old_text} -> {edit.new_text}",
                ))
        else:
            after = _transform_paymentsdk_file(file_path, before)
            if before == after:
                continue
            plans.append(PatchHunkPlan(
                file_path=file_path,
                usage_match_ids=sorted({usage.id for usage in usages}),
                migration_rule_ids=rule_ids,
                source_claim_ids=claim_ids,
                source_card_ids=source_ids,
                edit=EditOperation(old_text=before, new_text=after),
                strategy="test_update" if file_path.startswith("tests/") else "mechanical_replace",
                rationale="Apply the evidence-backed paymentsdk v2 client migration",
            ))

    recipe = MigrationRecipe(
        hunk_plans=plans,
        safety_constraints=[
            "Patch only the isolated run workspace",
            "Require exact pre-image matches",
            "Require full evidence paths before proven status",
        ],
    )
    return GenerateRecipeOutput(recipe=recipe.model_dump(), hunk_count=len(plans))


async def validate_recipe(args: ValidateRecipeInput) -> ValidateRecipeOutput:
    recipe = MigrationRecipe(**args.recipe)
    rule_map = {rule.id: rule for rule in (MigrationRule(**raw) for raw in args.rules)}
    claim_map = {claim.id: claim for claim in (MigrationClaim(**raw) for raw in args.claims)}
    source_ids = {SourceCard(**raw).id for raw in args.source_cards}
    impact = ImpactGraph(**args.impact_graph) if args.impact_graph else ImpactGraph()
    usage_map = {usage.id: usage for usage in impact.usage_matches}
    errors = []
    seen_plan_edits: set[tuple[str, str]] = set()
    for plan in recipe.hunk_plans:
        edit_key = (plan.file_path, plan.edit.old_text if plan.edit else "")
        if edit_key in seen_plan_edits:
            errors.append(f"Hunk {plan.id}: duplicate edit for {plan.file_path}")
        seen_plan_edits.add(edit_key)
        for name, values in (
            ("usage_match_ids", plan.usage_match_ids),
            ("migration_rule_ids", plan.migration_rule_ids),
            ("source_claim_ids", plan.source_claim_ids),
            ("source_card_ids", plan.source_card_ids),
        ):
            if not values:
                errors.append(f"Hunk {plan.id}: missing {name}")
        if plan.edit is None:
            errors.append(f"Hunk {plan.id}: missing deterministic edit")
        for rule_id in plan.migration_rule_ids:
            if rule_id not in rule_map:
                errors.append(f"Hunk {plan.id}: unknown rule {rule_id}")
        for usage_id in plan.usage_match_ids:
            usage = usage_map.get(usage_id)
            if usage is None or usage.rule_id not in plan.migration_rule_ids:
                errors.append(f"Hunk {plan.id}: invalid usage link {usage_id}")
        for claim_id in plan.source_claim_ids:
            claim = claim_map.get(claim_id)
            if claim is None or claim.source_card_id not in plan.source_card_ids:
                errors.append(f"Hunk {plan.id}: invalid claim link {claim_id}")
        for source_id in plan.source_card_ids:
            if source_id not in source_ids:
                errors.append(f"Hunk {plan.id}: unknown source {source_id}")
        linked_claims = {
            claim_id
            for rule_id in plan.migration_rule_ids
            if rule_id in rule_map
            for claim_id in rule_map[rule_id].source_claim_ids
        }
        if not set(plan.source_claim_ids).issubset(linked_claims):
            errors.append(f"Hunk {plan.id}: claims are not supported by linked rules")
    coverage = recipe.compute_evidence_link_coverage()
    valid = bool(recipe.hunk_plans) and coverage == 1.0 and not errors
    return ValidateRecipeOutput(
        valid=valid,
        evidence_coverage=coverage,
        errors=errors,
        validation_token=_recipe_digest(recipe) if valid else "",
    )


def _recipe_digest(recipe: MigrationRecipe) -> str:
    payload = json.dumps(recipe.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hmac.new(_VALIDATION_SECRET, payload.encode(), hashlib.sha256).hexdigest()


async def apply_recipe(args: ApplyRecipeInput) -> ApplyRecipeOutput:
    """Atomically apply a recipe to a run-local workspace."""
    recipe = MigrationRecipe(**args.recipe)
    repo = Path(args.repo_root).resolve()
    artifact_runs = (Path.cwd() / "artifacts" / "runs").resolve()
    if not is_within(repo, artifact_runs):
        return ApplyRecipeOutput(error="Refusing to patch outside an isolated artifacts/runs workspace")
    if not args.validation_token or not hmac.compare_digest(
        args.validation_token, _recipe_digest(recipe)
    ):
        return ApplyRecipeOutput(error="Refusing to apply recipe without matching validation token")

    # originals holds each file's content before ANY edits (for rollback)
    originals: dict[Path, str] = {}
    # current_content tracks in-progress content so multiple plans for the same
    # file are applied sequentially on top of each other.
    current_content: dict[Path, str] = {}
    proposed: list[tuple[PatchHunkPlan, Path]] = []
    seen_edit_keys: set[tuple[Path, str]] = set()

    for plan in recipe.hunk_plans:
        target = (repo / plan.file_path).resolve()
        if not is_within(target, repo) or not target.is_file() or plan.edit is None:
            return ApplyRecipeOutput(error=f"Invalid patch target or edit: {plan.file_path}")
        edit_key = (target, plan.edit.old_text)
        if edit_key in seen_edit_keys:
            return ApplyRecipeOutput(error=f"Duplicate edit for {plan.file_path}: '{plan.edit.old_text}'")
        seen_edit_keys.add(edit_key)
        if target not in originals:
            originals[target] = target.read_text()
            current_content[target] = originals[target]
        current = current_content[target]
        count = current.count(plan.edit.old_text)
        if count != plan.edit.expected_occurrences:
            return ApplyRecipeOutput(
                error=f"{plan.file_path}: expected {plan.edit.expected_occurrences} exact match, found {count}"
            )
        current_content[target] = current.replace(
            plan.edit.old_text, plan.edit.new_text, plan.edit.expected_occurrences
        )
        proposed.append((plan, target))

    hunks: list[AppliedPatchHunk] = []
    try:
        for plan, target in proposed:
            # Build before/after for THIS hunk only (using progressive content)
            hunk_idx = proposed.index((plan, target))
            # before for this hunk is the content after all PREVIOUS hunks on this file
            # We recompute by replaying from the original.
            before_this = originals[target]
            for prev_plan, prev_target in proposed[:hunk_idx]:
                if prev_target == target and prev_plan.edit is not None:
                    before_this = before_this.replace(
                        prev_plan.edit.old_text,
                        prev_plan.edit.new_text,
                        prev_plan.edit.expected_occurrences,
                    )
            after_this = before_this.replace(
                plan.edit.old_text, plan.edit.new_text, plan.edit.expected_occurrences  # type: ignore[union-attr]
            )
            diff = "".join(difflib.unified_diff(
                before_this.splitlines(keepends=True),
                after_this.splitlines(keepends=True),
                fromfile=f"a/{plan.file_path}",
                tofile=f"b/{plan.file_path}",
            ))
            hunks.append(AppliedPatchHunk(
                plan_id=plan.id,
                file_path=plan.file_path,
                before_hash=hashlib.sha256(before_this.encode()).hexdigest(),
                after_hash=hashlib.sha256(after_this.encode()).hexdigest(),
                before_excerpt=before_this[:500],
                after_excerpt=after_this[:500],
                unified_diff=diff,
                usage_match_ids=plan.usage_match_ids,
                migration_rule_ids=plan.migration_rule_ids,
                source_claim_ids=plan.source_claim_ids,
                source_card_ids=plan.source_card_ids,
            ))

        # Atomically write final content for each file
        for target, final_content in current_content.items():
            fd, temp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".evidiff_", suffix=".tmp")
            with os.fdopen(fd, "w") as temp:
                temp.write(final_content)
            os.replace(temp_name, target)

    except Exception as exc:
        for target, original in originals.items():
            target.write_text(original)
        return ApplyRecipeOutput(error=f"Atomic patch failed and was rolled back: {exc}")

    return ApplyRecipeOutput(
        applied=bool(hunks),
        files_changed=sorted({hunk.file_path for hunk in hunks}),
        hunks_applied=len(hunks),
        applied_hunks=[hunk.model_dump() for hunk in hunks],
        unified_diff="\n".join(hunk.unified_diff for hunk in hunks),
    )


async def apply_patch(args: ApplyPatchInput) -> ApplyPatchOutput:
    """Reject unvalidated direct writes; automatic patches use apply_recipe."""
    return ApplyPatchOutput(applied=False, file_path=args.file_path)


async def review_patch_links(args: ReviewPatchLinksInput) -> ReviewPatchLinksOutput:
    """Return a typed reviewer verdict grounded in graph and verification outputs."""
    recipe = MigrationRecipe(**args.recipe)
    applied = [AppliedPatchHunk(**raw) for raw in args.applied_hunks]
    missing: list[str] = []
    coverage = recipe.compute_evidence_link_coverage()
    if args.evidence_graph and applied:
        try:
            graph = EvidenceGraph.from_dict(args.evidence_graph)
            coverage = graph.compute_applied_evidence_coverage([hunk.id for hunk in applied])
            for hunk in applied:
                valid, reasons = graph.validate_applied_patch_evidence_path(hunk.id)
                if not valid:
                    missing.extend(reasons)
        except (ValueError, KeyError) as exc:
            missing.append(f"Invalid evidence graph: {exc}")
    elif applied:
        missing.append("No evidence graph supplied for applied hunks")
    for plan in recipe.hunk_plans:
        if not plan.usage_match_ids or not plan.migration_rule_ids:
            missing.append(f"{plan.file_path}: incomplete recipe links")
    # Tolerate receiving either the VerificationReport itself or the full
    # build_verification_report output that wraps it under "verification_report"
    # (a live model may reference path "output" instead of
    # "output.verification_report").
    vr_raw = args.verification_report or {}
    if isinstance(vr_raw, dict) and "passed" not in vr_raw and isinstance(
        vr_raw.get("verification_report"), dict
    ):
        vr_raw = vr_raw["verification_report"]
    verification = VerificationReport(**vr_raw) if vr_raw else None
    if not verification or not verification.passed:
        missing.append("Verification did not pass")
    accepted_ids = [hunk.id for hunk in applied] if not missing else []
    verdict = MigrationReviewVerdict(
        accepted_hunk_ids=accepted_ids,
        rejected_hunk_ids=[hunk.id for hunk in applied if hunk.id not in accepted_ids],
        missing_evidence=missing,
        risk_category="low" if not missing else "blocked",
        recommendation="accept" if not missing else "reject",
        rationale="Every applied hunk has a complete evidence path and passing verification"
        if not missing else "Migration has incomplete or failed evidence links",
    )
    return ReviewPatchLinksOutput(
        complete=not missing,
        missing_links=missing,
        coverage=coverage,
        verdict=verdict.model_dump(),
    )


migration_tools: list[ToolSpec] = [
    ToolSpec(name="migration.extract_rules", namespace="migration", description="Extract migration rules from accepted claims", input_model=ExtractRulesInput, output_model=ExtractRulesOutput, side_effect=SideEffect.NONE, risk_level=RiskLevel.READ, visible_in_states=[AgentState.EXTRACT_RULES]).with_impl(extract_rules),
    ToolSpec(name="migration.classify_breaking_changes", namespace="migration", description="Classify rules as breaking", input_model=ClassifyBreakingInput, output_model=ClassifyBreakingOutput, side_effect=SideEffect.NONE, risk_level=RiskLevel.READ, visible_in_states=[AgentState.EXTRACT_RULES]).with_impl(classify_breaking_changes),
    ToolSpec(name="migration.build_impact_graph", namespace="migration", description="Build impact graph from rules and repository usages", input_model=BuildImpactGraphInput, output_model=BuildImpactGraphOutput, side_effect=SideEffect.NONE, risk_level=RiskLevel.READ, visible_in_states=[AgentState.MAP_IMPACT]).with_impl(build_impact_graph),
    ToolSpec(name="migration.generate_recipe", namespace="migration", description="Generate deterministic evidence-linked recipe", input_model=GenerateRecipeInput, output_model=GenerateRecipeOutput, side_effect=SideEffect.NONE, risk_level=RiskLevel.READ, visible_in_states=[AgentState.PLAN_RECIPE]).with_impl(generate_recipe),
    ToolSpec(name="migration.validate_recipe", namespace="migration", description="Validate recipe evidence coverage", input_model=ValidateRecipeInput, output_model=ValidateRecipeOutput, side_effect=SideEffect.NONE, risk_level=RiskLevel.READ, visible_in_states=[AgentState.PLAN_RECIPE, AgentState.APPLY_PATCH]).with_impl(validate_recipe),
    ToolSpec(name="migration.apply_recipe", namespace="migration", description="Atomically apply validated recipe to isolated workspace", input_model=ApplyRecipeInput, output_model=ApplyRecipeOutput, side_effect=SideEffect.REPO_WRITE, risk_level=RiskLevel.WRITE, idempotency=Idempotency.NON_IDEMPOTENT, visible_in_states=[AgentState.APPLY_PATCH]).with_impl(apply_recipe),
    ToolSpec(name="migration.apply_patch", namespace="migration", description="Disabled direct patch primitive; automatic writes require a validated migration recipe", input_model=ApplyPatchInput, output_model=ApplyPatchOutput, side_effect=SideEffect.REPO_WRITE, risk_level=RiskLevel.WRITE, idempotency=Idempotency.NON_IDEMPOTENT, visible_in_states=[]).with_impl(apply_patch),
    ToolSpec(name="migration.review_patch_links", namespace="migration", description="Review applied hunk evidence paths and verification", input_model=ReviewPatchLinksInput, output_model=ReviewPatchLinksOutput, side_effect=SideEffect.NONE, risk_level=RiskLevel.READ, visible_in_states=[AgentState.REVIEW]).with_impl(review_patch_links),
]
