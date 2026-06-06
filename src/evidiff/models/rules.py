"""Rule plane models: MigrationRule."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


def _new_rule_id() -> str:
    import uuid
    return f"rule_{uuid.uuid4().hex[:12]}"


class MigrationRule(BaseModel):
    """Structured migration rule extracted from source claims."""

    id: str = Field(default_factory=_new_rule_id)
    kind: Literal[
        "removed_api", "renamed_api", "signature_change",
        "behavior_change", "config_change", "security_constraint",
    ] = "renamed_api"
    old_symbol: str | None = None
    new_symbol: str | None = None
    condition: str = ""
    replacement_guidance: str = ""
    source_claim_ids: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
