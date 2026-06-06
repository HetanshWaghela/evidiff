"""Repository intelligence plane models: UsageMatch, ImpactNode, ImpactEdge, ImpactGraph, TestTarget."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


def _new_id(prefix: str) -> str:
    import uuid
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class UsageMatch(BaseModel):
    """A concrete usage of a dependency symbol in the repository."""

    id: str = Field(default_factory=lambda: _new_id("usage"))
    rule_id: str = ""
    file_path: str = ""
    line_start: int = 0
    line_end: int = 0
    symbol: str = ""
    match_kind: Literal["import", "call", "config", "test", "doc"] = "call"
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class TestTarget(BaseModel):
    """A test file or function that covers affected code."""

    id: str = Field(default_factory=lambda: _new_id("test"))
    file_path: str = ""
    function_name: str = ""
    covers_symbols: list[str] = Field(default_factory=list)


class ImpactNode(BaseModel):
    """Node in the impact graph (file, symbol, or test)."""

    id: str = Field(default_factory=lambda: _new_id("inode"))
    kind: Literal["file", "symbol", "test", "rule"] = "file"
    label: str = ""
    metadata: dict = Field(default_factory=dict)


class ImpactEdge(BaseModel):
    """Edge in the impact graph."""

    id: str = Field(default_factory=lambda: _new_id("iedge"))
    source_id: str = ""
    target_id: str = ""
    kind: Literal["contains", "calls", "imports", "depends_on", "tested_by"] = "depends_on"


class ImpactGraph(BaseModel):
    """Graph of repository impact from migration rules."""

    nodes: list[ImpactNode] = Field(default_factory=list)
    edges: list[ImpactEdge] = Field(default_factory=list)
    usage_matches: list[UsageMatch] = Field(default_factory=list)
    affected_tests: list[TestTarget] = Field(default_factory=list)
    unresolved_risks: list[str] = Field(default_factory=list)
