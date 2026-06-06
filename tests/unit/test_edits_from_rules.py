"""Unit tests for _edits_from_rules and rule-driven apply_recipe."""

from __future__ import annotations

from pathlib import Path

import pytest

from evidiff.models.impact import UsageMatch
from evidiff.models.migration import EditOperation, MigrationRecipe, PatchHunkPlan
from evidiff.models.rules import MigrationRule
from evidiff.tools.migration import _edits_from_rules


# ---------------------------------------------------------------------------
# Fixtures: sample rules and file content
# ---------------------------------------------------------------------------

PYDANTIC_RULES = [
    MigrationRule(kind="renamed_api", old_symbol=".dict(", new_symbol=".model_dump(", confidence=0.95),
    MigrationRule(kind="renamed_api", old_symbol=".json(", new_symbol=".model_dump_json(", confidence=0.95),
    MigrationRule(kind="renamed_api", old_symbol=".copy(", new_symbol=".model_copy(", confidence=0.95),
    MigrationRule(kind="renamed_api", old_symbol="parse_obj(", new_symbol="model_validate(", confidence=0.95),
    MigrationRule(kind="renamed_api", old_symbol="parse_raw(", new_symbol="model_validate_json(", confidence=0.95),
]

SAMPLE_CONTENT = """\
from pydantic import BaseModel

class User(BaseModel):
    name: str

def get_data(u):
    return u.dict()

def from_dict(d):
    return User.parse_obj(d)

def clone(u):
    return u.copy(deep=True)
"""


def _make_usages(content: str, file_path: str) -> list[UsageMatch]:
    """Create UsageMatches for each rule that has a matching symbol in content."""
    usages = []
    for rule in PYDANTIC_RULES:
        if (rule.old_symbol or "") in content:
            usages.append(UsageMatch(
                rule_id=rule.id,
                file_path=file_path,
                line_start=1,
                line_end=1,
                symbol=rule.old_symbol or "",
                match_kind="call",
                confidence=0.9,
            ))
    return usages


class TestEditsFromRules:
    def test_produces_one_edit_per_matching_rule(self):
        file_path = "models.py"
        usages = _make_usages(SAMPLE_CONTENT, file_path)
        edits = _edits_from_rules(file_path, SAMPLE_CONTENT, PYDANTIC_RULES, usages)
        # Content has .dict(, parse_obj(, .copy( — 3 edits expected
        old_texts = {e.old_text for e in edits}
        assert ".dict(" in old_texts
        assert "parse_obj(" in old_texts
        assert ".copy(" in old_texts
        # .json( and parse_raw( are not in the content
        assert ".json(" not in old_texts
        assert "parse_raw(" not in old_texts

    def test_edit_expected_occurrences_matches_actual_count(self):
        content = "a.dict() and b.dict() and c.dict()"
        usages = [UsageMatch(
            rule_id=PYDANTIC_RULES[0].id,
            file_path="f.py",
            line_start=1, line_end=1,
            symbol=".dict(",
            match_kind="call",
            confidence=0.9,
        )]
        edits = _edits_from_rules("f.py", content, [PYDANTIC_RULES[0]], usages)
        assert len(edits) == 1
        assert edits[0].expected_occurrences == 3

    def test_new_text_is_correct_replacement(self):
        content = "x.dict()"
        usages = [UsageMatch(
            rule_id=PYDANTIC_RULES[0].id,
            file_path="f.py",
            line_start=1, line_end=1,
            symbol=".dict(",
            match_kind="call",
            confidence=0.9,
        )]
        edits = _edits_from_rules("f.py", content, [PYDANTIC_RULES[0]], usages)
        assert edits[0].new_text == ".model_dump("

    def test_no_edits_when_no_usage_for_file(self):
        # Usages have a different file_path
        usages = [UsageMatch(
            rule_id=PYDANTIC_RULES[0].id,
            file_path="other.py",
            line_start=1, line_end=1,
            symbol=".dict(",
            match_kind="call",
            confidence=0.9,
        )]
        edits = _edits_from_rules("f.py", ".dict()", PYDANTIC_RULES, usages)
        assert edits == []

    def test_no_edits_when_symbol_absent_in_content(self):
        content = "no old methods here"
        usages = [UsageMatch(
            rule_id=PYDANTIC_RULES[0].id,
            file_path="f.py",
            line_start=1, line_end=1,
            symbol=".dict(",
            match_kind="call",
            confidence=0.9,
        )]
        edits = _edits_from_rules("f.py", content, PYDANTIC_RULES, usages)
        assert edits == []

    def test_all_five_rules_produce_edits(self):
        content = (
            "u.dict()\n"
            "u.json()\n"
            "u.copy(deep=True)\n"
            "User.parse_obj(d)\n"
            "User.parse_raw(s)\n"
        )
        usages = []
        for rule in PYDANTIC_RULES:
            usages.append(UsageMatch(
                rule_id=rule.id,
                file_path="f.py",
                line_start=1, line_end=1,
                symbol=rule.old_symbol or "",
                match_kind="call",
                confidence=0.9,
            ))
        edits = _edits_from_rules("f.py", content, PYDANTIC_RULES, usages)
        assert len(edits) == 5
        new_texts = {e.new_text for e in edits}
        assert ".model_dump(" in new_texts
        assert ".model_dump_json(" in new_texts
        assert ".model_copy(" in new_texts
        assert "model_validate(" in new_texts
        assert "model_validate_json(" in new_texts

    def test_edit_operation_apply_transforms_correctly(self):
        """Applying the edit manually should produce correct output."""
        content = "return user.dict()\n"
        usages = [UsageMatch(
            rule_id=PYDANTIC_RULES[0].id,
            file_path="f.py",
            line_start=1, line_end=1,
            symbol=".dict(",
            match_kind="call",
            confidence=0.9,
        )]
        edits = _edits_from_rules("f.py", content, [PYDANTIC_RULES[0]], usages)
        assert len(edits) == 1
        edit = edits[0]
        result = content.replace(edit.old_text, edit.new_text, edit.expected_occurrences)
        assert result == "return user.model_dump()\n"


class TestApplyRecipeMultipleEditsPerFile:
    """Integration: apply_recipe handles multiple pydantic edits on one file."""

    @pytest.mark.asyncio
    async def test_two_edits_same_file_applied_sequentially(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        from evidiff.tools.migration import apply_recipe, ApplyRecipeInput
        from evidiff.models.evidence import MigrationClaim, SourceCard

        # Change cwd so artifact_runs resolves relative to tmp_path
        monkeypatch.chdir(tmp_path)

        # Create an isolated workspace under artifacts/runs/ structure
        runs_root = tmp_path / "artifacts" / "runs" / "test_pydantic_apply"
        workspace = runs_root / "workspace" / "repo"
        workspace.mkdir(parents=True)

        # Write a simple file with two v1 methods
        target_file = workspace / "models.py"
        target_file.write_text("u.dict()\nu.json()\n")

        # Build two rules
        r1 = MigrationRule(kind="renamed_api", old_symbol=".dict(", new_symbol=".model_dump(", confidence=0.95)
        r2 = MigrationRule(kind="renamed_api", old_symbol=".json(", new_symbol=".model_dump_json(", confidence=0.95)

        sc = SourceCard(
            url="fixture://migration_guide.md",
            title="Migration Guide",
            source_type="official_docs",
            authority_score=0.95,
            recency_score=0.9,
            claims=["old: .dict( new: .model_dump(", "old: .json( new: .model_dump_json("],
        )

        c1 = MigrationClaim(
            text="dict to model_dump",
            source_card_id=sc.id,
            quote="dict",
            confidence=0.95,
            accepted=True,
        )
        c2 = MigrationClaim(
            text="json to model_dump_json",
            source_card_id=sc.id,
            quote="json",
            confidence=0.95,
            accepted=True,
        )
        r1 = MigrationRule(
            kind="renamed_api", old_symbol=".dict(", new_symbol=".model_dump(",
            confidence=0.95, source_claim_ids=[c1.id],
        )
        r2 = MigrationRule(
            kind="renamed_api", old_symbol=".json(", new_symbol=".model_dump_json(",
            confidence=0.95, source_claim_ids=[c2.id],
        )

        from evidiff.models.impact import UsageMatch
        u1 = UsageMatch(rule_id=r1.id, file_path="models.py", line_start=1, line_end=1,
                        symbol=".dict(", match_kind="call", confidence=0.9)
        u2 = UsageMatch(rule_id=r2.id, file_path="models.py", line_start=2, line_end=2,
                        symbol=".json(", match_kind="call", confidence=0.9)

        plan1 = PatchHunkPlan(
            file_path="models.py",
            usage_match_ids=[u1.id],
            migration_rule_ids=[r1.id],
            source_claim_ids=[c1.id],
            source_card_ids=[sc.id],
            edit=EditOperation(old_text=".dict(", new_text=".model_dump(", expected_occurrences=1),
            strategy="mechanical_replace",
            rationale="dict to model_dump",
        )
        plan2 = PatchHunkPlan(
            file_path="models.py",
            usage_match_ids=[u2.id],
            migration_rule_ids=[r2.id],
            source_claim_ids=[c2.id],
            source_card_ids=[sc.id],
            edit=EditOperation(old_text=".json(", new_text=".model_dump_json(", expected_occurrences=1),
            strategy="mechanical_replace",
            rationale="json to model_dump_json",
        )

        recipe = MigrationRecipe(hunk_plans=[plan1, plan2])

        # Build a valid validation token
        from evidiff.tools.migration import _recipe_digest
        token = _recipe_digest(recipe)

        result = await apply_recipe(ApplyRecipeInput(
            recipe=recipe.model_dump(),
            repo_root=str(workspace),
            validation_token=token,
        ))

        assert result.error == "", f"Apply failed: {result.error}"
        assert result.applied is True
        assert result.hunks_applied == 2

        final_content = target_file.read_text()
        assert ".model_dump()" in final_content
        assert ".model_dump_json()" in final_content
        assert ".dict(" not in final_content
        assert ".json(" not in final_content
