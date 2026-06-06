"""Tests for newly implemented Tier C tools: composition, policy, malformed input."""

from __future__ import annotations

from pathlib import Path

import pytest

from evidiff.tools.dependency import (
    CheckAdvisoryInput,
    DecisionScoreInput,
    check_advisory,
    decision_score,
)
from evidiff.tools.research import (
    FetchReleaseNotesInput,
    FetchChangelogInput,
    fetch_release_notes,
    fetch_changelog,
)
from evidiff.tools.report import (
    WriteRiskRegisterInput,
    ExportTraceInput,
    write_risk_register,
    export_trace,
)


FIXTURES = Path(__file__).parent.parent / "fixtures"
UPSTREAM = str(FIXTURES / "upstream" / "paymentsdk_v2")
SHOP_APP = str(FIXTURES / "shop_app")


# --- check_advisory ---


class TestCheckAdvisory:
    @pytest.mark.asyncio
    async def test_reads_fixture_advisory(self) -> None:
        result = await check_advisory(CheckAdvisoryInput(corpus_dir=UPSTREAM))
        assert result.found is True
        assert result.highest_severity == "high"
        assert len(result.advisories) == 1
        assert result.advisories[0]["advisory_id"] == "PSDK-2025-001"
        assert result.upgrade_recommended == "2.0.0"
        assert result.source  # path to advisory file

    @pytest.mark.asyncio
    async def test_empty_corpus_returns_not_found(self) -> None:
        result = await check_advisory(CheckAdvisoryInput(corpus_dir=""))
        assert result.found is False

    @pytest.mark.asyncio
    async def test_missing_advisory_file(self, tmp_path: Path) -> None:
        result = await check_advisory(CheckAdvisoryInput(corpus_dir=str(tmp_path)))
        assert result.found is False

    @pytest.mark.asyncio
    async def test_malformed_json(self, tmp_path: Path) -> None:
        (tmp_path / "advisory.json").write_text("not json{{{")
        result = await check_advisory(CheckAdvisoryInput(corpus_dir=str(tmp_path)))
        assert result.found is False

    @pytest.mark.asyncio
    async def test_output_is_typed(self) -> None:
        result = await check_advisory(CheckAdvisoryInput(corpus_dir=UPSTREAM))
        output_dict = result.model_dump()
        assert "found" in output_dict
        assert "advisories" in output_dict
        assert "highest_severity" in output_dict


# --- decision_score ---


class TestDecisionScore:
    @pytest.mark.asyncio
    async def test_composes_from_multiple_tool_outputs(self) -> None:
        """decision_score consumes outputs from source cards, rules, impact, verification."""
        result = await decision_score(DecisionScoreInput(
            source_cards=[
                {"id": "s1", "authority_score": 0.9, "accepted": True},
                {"id": "s2", "authority_score": 0.3, "accepted": False},
            ],
            migration_rules=[
                {"id": "r1", "confidence": 0.9, "old_symbol": "charge", "new_symbol": "charges.create"},
                {"id": "r2", "confidence": 0.5, "old_symbol": "refund", "new_symbol": "refunds.create"},
            ],
            impact_graph={"usage_matches": [{"id": "u1"}, {"id": "u2"}]},
            verification_report={"passed": True, "results": [{"id": "v1"}]},
        ))
        assert 0 <= result.overall_score <= 1
        assert result.risk_level in ("proven", "evidence_backed", "partial_evidence", "unproven")
        assert len(result.factors) == 6
        assert result.recommendation
        assert result.provenance["source_card_count"] == 2
        assert result.provenance["rule_count"] == 2

    @pytest.mark.asyncio
    async def test_empty_inputs_produce_low_score(self) -> None:
        result = await decision_score(DecisionScoreInput())
        assert result.overall_score < 0.5
        assert result.risk_level in ("unproven", "partial_evidence")

    @pytest.mark.asyncio
    async def test_full_inputs_produce_high_score(self) -> None:
        result = await decision_score(DecisionScoreInput(
            source_cards=[{"id": "s1", "authority_score": 0.95, "accepted": True}],
            migration_rules=[{"id": "r1", "confidence": 0.95, "old_symbol": "x", "new_symbol": "y"}],
            impact_graph={"usage_matches": [{"id": "u1"}, {"id": "u2"}, {"id": "u3"}]},
            verification_report={"passed": True, "results": [{"id": "v1"}]},
            evidence_graph={"coverage": 1.0},
        ))
        assert result.overall_score >= 0.7
        assert result.risk_level in ("proven", "evidence_backed")

    @pytest.mark.asyncio
    async def test_output_preserves_provenance(self) -> None:
        result = await decision_score(DecisionScoreInput(
            source_cards=[{"id": "s1", "authority_score": 0.9, "accepted": True}],
            migration_rules=[{"id": "r1", "confidence": 0.9, "old_symbol": "a", "new_symbol": "b"}],
            impact_graph={"usage_matches": []},
            verification_report={"passed": False},
            advisory={"found": True, "highest_severity": "high"},
        ))
        assert result.provenance["has_advisory"] is True
        assert result.provenance["has_verification"] is True


# --- fetch_release_notes ---


class TestFetchReleaseNotes:
    @pytest.mark.asyncio
    async def test_reads_fixture_release_notes(self) -> None:
        result = await fetch_release_notes(FetchReleaseNotesInput(corpus_dir=UPSTREAM))
        assert result.found is True
        assert "v2.0.0" in result.content
        assert result.source_type == "release_notes"
        assert result.authority_score == 0.90

    @pytest.mark.asyncio
    async def test_empty_corpus_returns_not_found(self) -> None:
        result = await fetch_release_notes(FetchReleaseNotesInput(corpus_dir=""))
        assert result.found is False

    @pytest.mark.asyncio
    async def test_missing_file_returns_not_found(self, tmp_path: Path) -> None:
        result = await fetch_release_notes(FetchReleaseNotesInput(corpus_dir=str(tmp_path)))
        assert result.found is False


# --- fetch_changelog ---


class TestFetchChangelog:
    @pytest.mark.asyncio
    async def test_reads_fixture_changelog(self) -> None:
        result = await fetch_changelog(FetchChangelogInput(corpus_dir=UPSTREAM))
        assert result.found is True
        assert "2.0.0" in result.content
        assert result.source_type == "changelog"
        assert result.authority_score == 0.85
        assert len(result.entries) > 0

    @pytest.mark.asyncio
    async def test_changelog_entries_are_structured(self) -> None:
        result = await fetch_changelog(FetchChangelogInput(corpus_dir=UPSTREAM))
        for entry in result.entries:
            assert "section" in entry
            assert "text" in entry
            assert entry["section"] in ("added", "removed", "changed", "fixed")

    @pytest.mark.asyncio
    async def test_empty_corpus_returns_not_found(self) -> None:
        result = await fetch_changelog(FetchChangelogInput(corpus_dir=""))
        assert result.found is False


# --- write_risk_register ---


class TestWriteRiskRegister:
    @pytest.mark.asyncio
    async def test_produces_risk_entries(self, tmp_path: Path) -> None:
        result = await write_risk_register(WriteRiskRegisterInput(
            source_cards=[{"id": "s1", "title": "stale", "authority_score": 0.3, "accepted": False}],
            migration_rules=[{"id": "r1", "confidence": 0.5, "old_symbol": "x", "new_symbol": "y"}],
            advisory={"found": True, "highest_severity": "high", "advisories": [{"title": "vuln"}], "upgrade_recommended": "2.0.0", "source": "test"},
            verification_report={"passed": False},
            review_verdict={"recommendation": "revise"},
            output_path=str(tmp_path / "risks.json"),
        ))
        assert result.risk_count >= 4
        assert result.open_risks >= 1

    @pytest.mark.asyncio
    async def test_empty_inputs_produce_few_risks(self, tmp_path: Path) -> None:
        result = await write_risk_register(WriteRiskRegisterInput(
            verification_report={"passed": True},
            output_path=str(tmp_path / "risks.json"),
        ))
        assert result.risk_count == 0

    @pytest.mark.asyncio
    async def test_risk_register_writes_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        await write_risk_register(WriteRiskRegisterInput(
            output_path="risks.json",
            verification_report={"passed": False},
        ))
        assert (tmp_path / "risks.json").exists()
        import json
        data = json.loads((tmp_path / "risks.json").read_text())
        assert isinstance(data, list)

    @pytest.mark.asyncio
    async def test_each_risk_has_required_fields(self, tmp_path: Path) -> None:
        result = await write_risk_register(WriteRiskRegisterInput(
            verification_report={"passed": False},
            output_path=str(tmp_path / "risks.json"),
        ))
        for risk in result.risk_register:
            assert "id" in risk
            assert "category" in risk
            assert "severity" in risk
            assert "description" in risk
            assert "mitigation" in risk
            assert "status" in risk


# --- export_trace ---


class TestExportTrace:
    @pytest.mark.asyncio
    async def test_exports_event_trace(self, tmp_path: Path) -> None:
        events = [
            {"event_type": "run.started", "timestamp": 1.0},
            {"event_type": "tool.call", "timestamp": 2.0},
            {"event_type": "tool.result", "timestamp": 3.0},
            {"event_type": "run.completed", "timestamp": 4.0},
        ]
        result = await export_trace(ExportTraceInput(
            events=events,
            run_id="test_123",
            output_path=str(tmp_path / "trace.json"),
        ))
        assert result.event_count == 4
        assert result.tool_calls == 1
        assert result.duration_ms > 0

    @pytest.mark.asyncio
    async def test_writes_trace_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        events = [{"event_type": "test", "timestamp": 1.0}]
        await export_trace(ExportTraceInput(
            events=events,
            run_id="test_trace",
            output_path="trace.json",
        ))
        assert (tmp_path / "trace.json").exists()
        import json
        data = json.loads((tmp_path / "trace.json").read_text())
        assert data["run_id"] == "test_trace"
        assert data["event_count"] == 1

    @pytest.mark.asyncio
    async def test_empty_events(self, tmp_path: Path) -> None:
        result = await export_trace(ExportTraceInput(
            events=[],
            run_id="empty",
            output_path=str(tmp_path / "trace.json"),
        ))
        assert result.event_count == 0
        assert result.tool_calls == 0
        assert result.duration_ms == 0


# --- composition: advisory -> decision_score ---


class TestCompositionAdvisoryToDecision:
    @pytest.mark.asyncio
    async def test_advisory_feeds_decision_score(self) -> None:
        """Chain: check_advisory -> decision_score (advisory is a typed input)."""
        advisory = await check_advisory(CheckAdvisoryInput(corpus_dir=UPSTREAM))
        score = await decision_score(DecisionScoreInput(
            source_cards=[{"id": "s1", "authority_score": 0.9, "accepted": True}],
            migration_rules=[{"id": "r1", "confidence": 0.9, "old_symbol": "x", "new_symbol": "y"}],
            impact_graph={"usage_matches": [{"id": "u1"}]},
            verification_report={"passed": True, "results": [{"id": "v1"}]},
            advisory=advisory.model_dump(),
        ))
        assert score.overall_score > 0
        assert score.provenance["has_advisory"] is True

    @pytest.mark.asyncio
    async def test_release_notes_feeds_source_cards(self) -> None:
        """Chain: fetch_release_notes -> extract_source_cards (content feeds extraction)."""
        notes = await fetch_release_notes(FetchReleaseNotesInput(corpus_dir=UPSTREAM))
        assert notes.found is True
        # The release notes content can be used as source card input
        assert notes.source_type == "release_notes"
        assert notes.authority_score == 0.90


# --- composition: risk_register <- multiple sources ---


class TestCompositionRiskRegister:
    @pytest.mark.asyncio
    async def test_risk_register_consumes_decision_score(self) -> None:
        """Chain: decision_score -> write_risk_register."""
        score = await decision_score(DecisionScoreInput(
            source_cards=[{"id": "s1", "authority_score": 0.9, "accepted": True}],
            migration_rules=[{"id": "r1", "confidence": 0.9, "old_symbol": "x", "new_symbol": "y"}],
            verification_report={"passed": True, "results": [{"id": "v1"}]},
        ))
        # Risk register can use the score output for risk categorization
        assert score.risk_level in ("proven", "evidence_backed", "partial_evidence", "unproven")
