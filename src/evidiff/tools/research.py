"""Research tools: extract_source_cards, rank_sources, fetch_release_notes, fetch_changelog."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from evidiff.models.evidence import MigrationClaim, SourceCard
from evidiff.runtime.registry import ToolSpec, SideEffect, RiskLevel, AgentState


class ExtractSourceCardsInput(BaseModel):
    corpus_dir: str = ""
    files: list[str] = Field(default_factory=list)


class ExtractSourceCardsOutput(BaseModel):
    source_cards: list[dict[str, Any]] = Field(default_factory=list)
    total_extracted: int = 0


class RankSourcesInput(BaseModel):
    source_cards: list[dict[str, Any]] = Field(default_factory=list)
    authority_threshold: float = 0.75


class RankedSource(BaseModel):
    source_card: dict[str, Any]
    rank_score: float = 0.0
    accepted: bool = True
    rejection_reason: str = ""


class RankSourcesOutput(BaseModel):
    ranked: list[dict[str, Any]] = Field(default_factory=list)
    accepted: list[dict[str, Any]] = Field(default_factory=list)
    rejected: list[dict[str, Any]] = Field(default_factory=list)


class ExtractClaimsInput(BaseModel):
    source_cards: list[dict[str, Any]] = Field(default_factory=list)


class ExtractClaimsOutput(BaseModel):
    claims: list[dict[str, Any]] = Field(default_factory=list)
    total_extracted: int = 0


# Source type authority scores
SOURCE_AUTHORITY: dict[str, float] = {
    "official_docs": 0.95,
    "release_notes": 0.90,
    "changelog": 0.85,
    "advisory": 0.92,
    "fixture": 0.80,
    "issue": 0.70,
    "example": 0.65,
    "blog": 0.50,
}


def _classify_source_type(filename: str) -> str:
    name = filename.lower()
    if "migration" in name or "upgrade" in name:
        return "official_docs"
    if "release" in name:
        return "release_notes"
    if "changelog" in name:
        return "changelog"
    if "advisory" in name or "security" in name:
        return "advisory"
    if "stale" in name or "blog" in name or "post" in name:
        return "blog"
    if "issue" in name:
        return "issue"
    if "example" in name:
        return "example"
    return "fixture"


async def extract_source_cards(args: ExtractSourceCardsInput) -> ExtractSourceCardsOutput:
    """Extract source cards from upstream corpus files."""
    cards = []

    if args.corpus_dir:
        corpus = Path(args.corpus_dir)
        if corpus.exists():
            for f in sorted(corpus.iterdir()):
                if f.is_file() and not f.name.startswith("."):
                    args.files.append(str(f))

    for filepath in args.files:
        p = Path(filepath)
        if not p.exists():
            continue
        content = p.read_text()
        source_type = _classify_source_type(p.name)
        authority = SOURCE_AUTHORITY.get(source_type, 0.5)

        claims = []
        for line in content.splitlines():
            line = line.strip()
            # Handle numbered lists, bullet points
            if line.startswith("- ") or line.startswith("* "):
                claim = line[2:].strip()
                if claim and len(claim) > 10:
                    claims.append(claim)
            elif len(line) > 3 and line[0].isdigit() and line[1] in ".)" :
                claim = line[2:].strip()
                if claim and len(claim) > 10:
                    claims.append(claim)

        card = SourceCard(
            url=f"fixture://{p.name}",
            title=p.stem.replace("_", " ").title(),
            source_type=source_type,
            authority_score=authority,
            recency_score=0.8 if source_type != "blog" else 0.3,
            claims=claims[:20],
            content_artifact_id="",
        )
        cards.append(card.model_dump())

    return ExtractSourceCardsOutput(
        source_cards=cards,
        total_extracted=len(cards),
    )


async def rank_sources(args: RankSourcesInput) -> RankSourcesOutput:
    """Rank source cards by authority and recency, reject stale sources."""
    ranked = []
    accepted = []
    rejected = []

    for card_data in args.source_cards:
        card = SourceCard(**card_data)
        rank_score = (card.authority_score * 0.7) + (card.recency_score * 0.3)
        is_accepted = card.authority_score >= args.authority_threshold

        entry = {
            **card.model_dump(),
            "rank_score": round(rank_score, 3),
            "accepted": is_accepted,
            "rejection_reason": "" if is_accepted else f"Authority {card.authority_score:.2f} < threshold {args.authority_threshold}",
        }
        ranked.append(entry)

        if is_accepted:
            accepted.append(entry)
        else:
            rejected.append(entry)

    ranked.sort(key=lambda x: x["rank_score"], reverse=True)

    return RankSourcesOutput(
        ranked=ranked,
        accepted=accepted,
        rejected=rejected,
    )


async def extract_claims(args: ExtractClaimsInput) -> ExtractClaimsOutput:
    """Extract accepted, source-linked claims from ranked source cards."""
    claims: list[dict[str, Any]] = []
    for card_data in args.source_cards:
        card = SourceCard(**card_data)
        if card_data.get("accepted") is False:
            continue
        for statement in card.claims:
            claims.append(MigrationClaim(
                text=statement,
                subject="paymentsdk_v2_migration",
                source_card_id=card.id,
                quote=statement,
                confidence=max(card.authority_score, 0.5),
                accepted=True,
            ).model_dump())
    return ExtractClaimsOutput(claims=claims, total_extracted=len(claims))


research_tools: list[ToolSpec] = [
    ToolSpec(
        name="research.extract_source_cards",
        namespace="research",
        description="Extract source cards from upstream corpus files",
        input_model=ExtractSourceCardsInput,
        output_model=ExtractSourceCardsOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.RESEARCH_UPSTREAM, AgentState.EXTRACT_RULES],
    ).with_impl(extract_source_cards),
    ToolSpec(
        name="research.rank_sources",
        namespace="research",
        description="Rank source cards by authority, reject stale sources",
        input_model=RankSourcesInput,
        output_model=RankSourcesOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.RESEARCH_UPSTREAM, AgentState.EXTRACT_RULES],
    ).with_impl(rank_sources),
    ToolSpec(
        name="research.extract_claims",
        namespace="research",
        description="Extract accepted claims linked to ranked source cards",
        input_model=ExtractClaimsInput,
        output_model=ExtractClaimsOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.EXTRACT_RULES],
    ).with_impl(extract_claims),
]


# --- fetch_release_notes ---


class FetchReleaseNotesInput(BaseModel):
    corpus_dir: str = ""
    package_name: str = ""
    version: str = ""


class FetchReleaseNotesOutput(BaseModel):
    found: bool = False
    content: str = ""
    title: str = ""
    source_type: str = "release_notes"
    source_url: str = ""
    authority_score: float = 0.0


async def fetch_release_notes(args: FetchReleaseNotesInput) -> FetchReleaseNotesOutput:
    """Fetch release notes for a dependency version.

    Reads from the local fixture corpus when available. When corpus_dir
    is empty or no release_notes file exists, returns found=False.
    Network fetch is not implemented; this tool reads fixture data only.
    """
    if not args.corpus_dir:
        return FetchReleaseNotesOutput()

    corpus = Path(args.corpus_dir)
    candidate_names = [
        "release_notes.md",
        f"release_notes_{args.version}.md" if args.version else "",
        "RELEASES.md",
    ]

    for name in candidate_names:
        if not name:
            continue
        path = corpus / name
        if path.exists():
            content = path.read_text()
            title_line = content.split("\n", 1)[0].lstrip("# ").strip()
            return FetchReleaseNotesOutput(
                found=True,
                content=content,
                title=title_line or f"{args.package_name} Release Notes",
                source_type="release_notes",
                source_url=f"fixture://{path.name}",
                authority_score=0.90,
            )

    return FetchReleaseNotesOutput()


# --- fetch_changelog ---


class FetchChangelogInput(BaseModel):
    corpus_dir: str = ""
    package_name: str = ""
    version: str = ""


class FetchChangelogOutput(BaseModel):
    found: bool = False
    content: str = ""
    title: str = ""
    source_type: str = "changelog"
    source_url: str = ""
    authority_score: float = 0.0
    entries: list[dict[str, str]] = Field(default_factory=list)


async def fetch_changelog(args: FetchChangelogInput) -> FetchChangelogOutput:
    """Fetch changelog entries for a dependency.

    Reads from the local fixture corpus when available. Parses changelog
    format into structured entries (added/removed/changed/fixed) that
    downstream rule extraction can consume. Preserves provenance via
    source_url and authority_score.
    """
    if not args.corpus_dir:
        return FetchChangelogOutput()

    corpus = Path(args.corpus_dir)
    candidate_names = [
        "changelog.md",
        "CHANGELOG.md",
        f"changelog_{args.version}.md" if args.version else "",
    ]

    for name in candidate_names:
        if not name:
            continue
        path = corpus / name
        if path.exists():
            content = path.read_text()
            title_line = content.split("\n", 1)[0].lstrip("# ").strip()

            entries: list[dict[str, str]] = []
            current_section = ""
            for line in content.splitlines():
                stripped = line.strip()
                if stripped.startswith("### "):
                    current_section = stripped[4:].strip().lower()
                elif stripped.startswith("- ") and current_section:
                    entries.append({
                        "section": current_section,
                        "text": stripped[2:].strip(),
                    })

            return FetchChangelogOutput(
                found=True,
                content=content,
                title=title_line or f"{args.package_name} Changelog",
                source_type="changelog",
                source_url=f"fixture://{path.name}",
                authority_score=0.85,
                entries=entries,
            )

    return FetchChangelogOutput()


research_tools.extend([
    ToolSpec(
        name="research.fetch_release_notes",
        namespace="research",
        description="Fetch release notes for a dependency version from fixture corpus",
        input_model=FetchReleaseNotesInput,
        output_model=FetchReleaseNotesOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.RESEARCH_UPSTREAM],
    ).with_impl(fetch_release_notes),
    ToolSpec(
        name="research.fetch_changelog",
        namespace="research",
        description="Fetch and parse changelog entries from fixture corpus",
        input_model=FetchChangelogInput,
        output_model=FetchChangelogOutput,
        side_effect=SideEffect.NONE,
        risk_level=RiskLevel.READ,
        visible_in_states=[AgentState.RESEARCH_UPSTREAM],
    ).with_impl(fetch_changelog),
])
