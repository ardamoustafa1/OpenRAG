from unittest.mock import MagicMock, patch

import pytest

from app.core.secrets import (
    EnvSecretsProvider,
    SecretsProviderError,
    VaultSecretsProvider,
    bootstrap_secrets,
    build_secrets_provider,
)


def test_env_provider_returns_none_for_everything():
    provider = EnvSecretsProvider()
    assert provider.get_secret("anything") is None


def _fake_hvac_client(secret_data: dict[str, str], authenticated: bool = True):
    client = MagicMock()
    client.is_authenticated.return_value = authenticated
    client.secrets.kv.v2.read_secret_version.return_value = {
        "data": {"data": secret_data}
    }
    return client


def test_vault_provider_loads_and_caches_secrets():
    fake_client = _fake_hvac_client({"secret_key": "vault-signing-key"})
    with patch("app.core.secrets.hvac.Client", return_value=fake_client):
        provider = VaultSecretsProvider(
            url="http://vault:8200", token="fake-token", path="openrag/backend"
        )

    assert provider.get_secret("secret_key") == "vault-signing-key"
    assert provider.get_secret("nonexistent") is None


def test_vault_provider_raises_on_auth_failure():
    fake_client = _fake_hvac_client({}, authenticated=False)
    with patch("app.core.secrets.hvac.Client", return_value=fake_client):
        with pytest.raises(SecretsProviderError, match="authentication failed"):
            VaultSecretsProvider(url="http://vault:8200", token="bad-token")


def test_vault_provider_raises_when_hvac_not_installed():
    with patch("app.core.secrets.hvac", None):
        with pytest.raises(SecretsProviderError, match="hvac"):
            VaultSecretsProvider(url="http://vault:8200", token="t")


def test_vault_provider_refresh_reloads_secrets():
    fake_client = _fake_hvac_client({"secret_key": "v1"})
    with patch("app.core.secrets.hvac.Client", return_value=fake_client):
        provider = VaultSecretsProvider(url="http://vault:8200", token="t")
    assert provider.get_secret("secret_key") == "v1"

    fake_client.secrets.kv.v2.read_secret_version.return_value = {
        "data": {"data": {"secret_key": "v2-after-rotation"}}
    }
    provider.refresh()
    assert provider.get_secret("secret_key") == "v2-after-rotation"


def test_build_secrets_provider_env_default():
    raw_settings = MagicMock(SECRETS_PROVIDER="env")
    provider = build_secrets_provider(raw_settings)
    assert isinstance(provider, EnvSecretsProvider)


def test_build_secrets_provider_vault_requires_addr_and_token():
    raw_settings = MagicMock(
        SECRETS_PROVIDER="vault", VAULT_ADDR=None, VAULT_TOKEN=None
    )
    with pytest.raises(SecretsProviderError, match="VAULT_ADDR"):
        build_secrets_provider(raw_settings)


def test_bootstrap_secrets_overrides_only_matched_fields():
    fake_settings = MagicMock(
        SECRETS_PROVIDER="vault",
        VAULT_ADDR="http://vault:8200",
        VAULT_TOKEN="t",
        VAULT_KV_MOUNT="secret",
        VAULT_SECRET_PATH="openrag/backend",
        VAULT_NAMESPACE=None,
    )
    fake_provider = MagicMock()
    fake_provider.get_secret.side_effect = lambda key: (
        "vault-value" if key == "secret_key" else None
    )

    with patch("app.core.secrets.build_secrets_provider", return_value=fake_provider):
        result = bootstrap_secrets(fake_settings)

    assert result.SECRET_KEY == "vault-value"


def test_bootstrap_secrets_noop_when_provider_is_env():
    fake_settings = MagicMock(SECRETS_PROVIDER="env")
    result = bootstrap_secrets(fake_settings)
    assert result is fake_settings
