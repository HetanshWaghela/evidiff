"""Smoke tests for deterministic Tier B registry primitives."""

from __future__ import annotations

from pathlib import Path

import pytest

from evidiff.tools.tier_b import (
    CompareVersionsInput,
    RepoPathInput,
    RepoRootInput,
    SourcesInput,
    compare_versions,
    dedupe_sources,
    detect_managers,
    read_file,
)


@pytest.mark.asyncio
async def test_detect_managers_and_read_file() -> None:
    root = Path("tests/fixtures/shop_app")
    managers = await detect_managers(RepoRootInput(repo_root=str(root)))
    assert "pip" in managers.managers
    content = await read_file(RepoPathInput(repo_root=str(root), path="requirements.txt"))
    assert content.exists is True
    assert "paymentsdk" in content.content


@pytest.mark.asyncio
async def test_version_compare_and_source_dedupe() -> None:
    comparison = await compare_versions(CompareVersionsInput(current="1.4.0", target="2.0.0"))
    assert comparison.relation == "upgrade"
    deduped = await dedupe_sources(SourcesInput(source_cards=[
        {"id": "a", "url": "https://example.test/guide"},
        {"id": "b", "url": "https://example.test/guide"},
    ]))
    assert deduped.removed_count == 1
