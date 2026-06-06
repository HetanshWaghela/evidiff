"""Shared test fixtures."""

from __future__ import annotations

import pytest
from pathlib import Path


@pytest.fixture
def fixture_root() -> Path:
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def shop_app(fixture_root: Path) -> Path:
    return fixture_root / "shop_app"


@pytest.fixture
def upstream_corpus(fixture_root: Path) -> Path:
    return fixture_root / "upstream" / "paymentsdk_v2"
