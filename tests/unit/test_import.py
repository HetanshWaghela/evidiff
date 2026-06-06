"""Package import smoke tests."""

from __future__ import annotations


def test_package_imports() -> None:
    import evidiff
    assert evidiff.__version__ == "0.1.0"


def test_config_imports() -> None:
    from evidiff.config import load_config
    config = load_config()
    assert config.groq.base_url == "https://api.groq.com/openai/v1"
    assert config.allow_network is False
