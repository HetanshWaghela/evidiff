"""Tests for centralized configuration."""

from __future__ import annotations

from pathlib import Path

import pytest

from evidiff.config import EvidiffConfig, GroqConfig
from evidiff.runtime.errors import ConfigError, MissingCredentials, InvalidConfigValue


class TestGroqConfigDefaults:
    def test_default_base_url(self) -> None:
        config = GroqConfig()
        assert config.base_url == "https://api.groq.com/openai/v1"

    def test_default_model_tool(self) -> None:
        config = GroqConfig()
        assert config.model_tool == "openai/gpt-oss-120b"

    def test_default_model_structured(self) -> None:
        config = GroqConfig()
        assert config.model_structured == "openai/gpt-oss-120b"

    def test_default_api_key_empty(self) -> None:
        config = GroqConfig()
        assert config.api_key == ""

    def test_has_credentials_false_when_empty(self) -> None:
        config = GroqConfig()
        assert config.has_credentials() is False

    def test_has_credentials_true_when_set(self) -> None:
        config = GroqConfig(api_key="test-key")
        assert config.has_credentials() is True

    def test_has_credentials_false_when_whitespace(self) -> None:
        config = GroqConfig(api_key="   ")
        assert config.has_credentials() is False


class TestGroqConfigRedaction:
    def test_api_key_not_in_repr(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GROQ_API_KEY", "super-secret-key-12345")
        config = GroqConfig()
        r = repr(config)
        assert "super-secret-key-12345" not in r
        assert "REDACTED" in r

    def test_api_key_not_in_str(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GROQ_API_KEY", "super-secret-key-12345")
        config = GroqConfig()
        s = str(config)
        assert "super-secret-key-12345" not in s


class TestGroqConfigValidation:
    def test_invalid_base_url_rejected(self) -> None:
        with pytest.raises(Exception):
            GroqConfig(base_url="ftp://invalid")

    def test_invalid_base_url_no_scheme(self) -> None:
        with pytest.raises(Exception):
            GroqConfig(base_url="api.groq.com")

    def test_valid_base_url_http(self) -> None:
        config = GroqConfig(base_url="http://localhost:8080")
        assert config.base_url == "http://localhost:8080"

    def test_valid_base_url_https(self) -> None:
        config = GroqConfig(base_url="https://custom.api.com/v1")
        assert config.base_url == "https://custom.api.com/v1"


class TestGroqConfigPrecedence:
    def test_explicit_overrides_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GROQ_BASE_URL", "https://env-override.com")
        config = GroqConfig(base_url="https://explicit.com")
        assert config.base_url == "https://explicit.com"

    def test_env_overrides_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GROQ_BASE_URL", "https://env-value.com")
        config = GroqConfig()
        assert config.base_url == "https://env-value.com"

    def test_default_used_when_no_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("GROQ_BASE_URL", raising=False)
        config = GroqConfig()
        assert config.base_url == "https://api.groq.com/openai/v1"

    def test_explicit_overrides_dotenv(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        dotenv_file = tmp_path / ".env"
        dotenv_file.write_text("GROQ_BASE_URL=https://dotenv-value.com\n")
        config = GroqConfig(base_url="https://explicit.com", _env_file=str(dotenv_file))
        assert config.base_url == "https://explicit.com"


class TestGroqConfigDotenvLoading:
    def test_dotenv_values_loaded(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.delenv("GROQ_BASE_URL", raising=False)
        monkeypatch.delenv("GROQ_MODEL_TOOL", raising=False)
        dotenv_file = tmp_path / ".env"
        dotenv_file.write_text(
            "GROQ_BASE_URL=https://dotenv-api.com\n"
            "GROQ_MODEL_TOOL=dotenv-model\n"
        )
        config = GroqConfig(_env_file=str(dotenv_file))
        assert config.base_url == "https://dotenv-api.com"
        assert config.model_tool == "dotenv-model"

    def test_dotenv_does_not_override_env(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setenv("GROQ_BASE_URL", "https://env-value.com")
        dotenv_file = tmp_path / ".env"
        dotenv_file.write_text("GROQ_BASE_URL=https://dotenv-value.com\n")
        config = GroqConfig(_env_file=str(dotenv_file))
        assert config.base_url == "https://env-value.com"

    def test_plain_config_does_not_auto_load_cwd_dotenv(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".env").write_text("GROQ_API_KEY=must-not-load\n")
        assert GroqConfig().api_key == ""


class TestEvidiffConfigDefaults:
    def test_default_allow_network_false(self) -> None:
        config = EvidiffConfig()
        assert config.allow_network is False

    def test_default_artifact_root(self) -> None:
        config = EvidiffConfig()
        assert config.artifact_root == Path("artifacts")

    def test_default_repo_root_is_cwd(self) -> None:
        config = EvidiffConfig()
        assert config.repo_root == Path.cwd()

    def test_explicit_values(self) -> None:
        config = EvidiffConfig(
            allow_network=True,
            artifact_root="/tmp/artifacts",
            repo_root="/tmp/repo",
        )
        assert config.allow_network is True
        assert config.artifact_root == Path("/tmp/artifacts")
        assert config.repo_root == Path("/tmp/repo")


class TestEvidiffConfigFromEnv:
    def test_from_env_with_dotenv(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
        monkeypatch.delenv("GROQ_BASE_URL", raising=False)
        dotenv_file = tmp_path / ".env"
        dotenv_file.write_text("GROQ_API_KEY=dotenv-key\nGROQ_BASE_URL=https://dotenv.com\n")
        config = EvidiffConfig.from_env(dotenv_path=dotenv_file)
        assert config.groq.api_key == "dotenv-key"
        assert config.groq.base_url == "https://dotenv.com"

    def test_from_env_explicit_overrides_dotenv(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
        monkeypatch.delenv("GROQ_BASE_URL", raising=False)
        dotenv_file = tmp_path / ".env"
        dotenv_file.write_text("GROQ_BASE_URL=https://dotenv.com\n")
        config = EvidiffConfig.from_env(
            dotenv_path=dotenv_file,
            allow_network=True,
            artifact_root="/custom",
        )
        assert config.allow_network is True
        assert config.artifact_root == Path("/custom")

    def test_from_env_auto_discovers_dotenv(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
        monkeypatch.delenv("GROQ_BASE_URL", raising=False)
        monkeypatch.chdir(tmp_path)
        dotenv_file = tmp_path / ".env"
        dotenv_file.write_text("GROQ_BASE_URL=https://auto-discovered.com\n")
        config = EvidiffConfig.from_env()
        assert config.groq.base_url == "https://auto-discovered.com"


class TestEvidiffConfigBuildGroqClient:
    def test_build_client_with_credentials(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GROQ_API_KEY", "test-key")
        config = EvidiffConfig()
        client = config.build_groq_client()
        assert client.api_key == "test-key"
        assert client.base_url == "https://api.groq.com/openai/v1"

    def test_build_client_raises_on_missing_key(self) -> None:
        config = EvidiffConfig()
        with pytest.raises(MissingCredentials, match="GROQ_API_KEY is required"):
            config.build_groq_client()

    def test_build_client_explicit_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GROQ_API_KEY", "env-key")
        config = EvidiffConfig()
        client = config.build_groq_client(api_key="override-key")
        assert client.api_key == "override-key"

    def test_build_client_model_overrides(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GROQ_API_KEY", "test-key")
        config = EvidiffConfig()
        client = config.build_groq_client(
            model_tool="custom-model",
            model_structured="custom-structured",
            base_url="https://custom.api.com",
        )
        assert client.model_tool == "custom-model"
        assert client.model_structured == "custom-structured"
        assert client.base_url == "https://custom.api.com"


class TestEvidiffConfigRedaction:
    def test_repr_redacts_api_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GROQ_API_KEY", "super-secret-12345")
        config = EvidiffConfig()
        r = repr(config)
        assert "super-secret-12345" not in r
        assert "REDACTED" in r


class TestNoRealEnvLeakage:
    """Ensure tests don't accidentally consume the developer's real .env."""

    def test_groq_config_reads_default_when_env_cleared(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
        monkeypatch.delenv("GROQ_BASE_URL", raising=False)
        monkeypatch.delenv("GROQ_MODEL_TOOL", raising=False)
        monkeypatch.delenv("GROQ_MODEL_STRUCTURED", raising=False)
        config = GroqConfig()
        assert config.api_key == ""
        assert config.base_url == "https://api.groq.com/openai/v1"
        assert config.model_tool == "openai/gpt-oss-120b"
        assert config.model_structured == "openai/gpt-oss-120b"


class TestNetworkDisabledByDefault:
    def test_network_disabled_by_default(self) -> None:
        config = EvidiffConfig()
        assert config.allow_network is False

    def test_network_can_be_enabled(self) -> None:
        config = EvidiffConfig(allow_network=True)
        assert config.allow_network is True


class TestConfigErrorTypes:
    def test_missing_credentials_is_config_error(self) -> None:
        with pytest.raises(ConfigError):
            raise MissingCredentials("test")

    def test_invalid_config_value_is_config_error(self) -> None:
        with pytest.raises(ConfigError):
            raise InvalidConfigValue("key", "bad value")

    def test_missing_credentials_message(self) -> None:
        exc = MissingCredentials("GROQ_API_KEY missing")
        assert "GROQ_API_KEY missing" in str(exc)

    def test_invalid_config_value_message(self) -> None:
        exc = InvalidConfigValue("GROQ_BASE_URL", "bad url")
        assert "GROQ_BASE_URL" in str(exc)
        assert "bad url" in str(exc)
