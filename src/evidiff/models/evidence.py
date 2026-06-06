"""Evidence plane models: SourceCard, MigrationClaim."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str = "src") -> str:
    import uuid
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class SourceCard(BaseModel):
    """Upstream source evidence card."""

    id: str = Field(default_factory=lambda: _new_id("src"))
    url: str = ""
    title: str = ""
    source_type: Literal[
        "official_docs", "release_notes", "changelog", "advisory",
        "issue", "example", "blog", "fixture",
    ] = "fixture"
    authority_score: float = Field(default=0.5, ge=0.0, le=1.0)
    recency_score: float = Field(default=0.5, ge=0.0, le=1.0)
    fetched_at: datetime = Field(default_factory=_now)
    claims: list[str] = Field(default_factory=list)
    content_artifact_id: str = ""


class MigrationClaim(BaseModel):
    """A specific claim extracted from a source card."""

    id: str = Field(default_factory=lambda: _new_id("claim"))
    text: str = ""
    subject: str = ""
    source_card_id: str = ""
    quote: str = ""
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    accepted: bool = True
    rejection_reason: str | None = None


class RejectedSource(BaseModel):
    """A source that was rejected during ranking."""

    source_card_id: str
    reason: str
