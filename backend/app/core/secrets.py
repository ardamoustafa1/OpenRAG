"""Secrets provider abstraction: environment variables (default) or
HashiCorp Vault (KV v2), so operators can prove secrets are centrally
managed, access-controlled, and rotatable — not scattered across .env files.

Design: `bootstrap_secrets(settings)` runs once, right after `Settings()` is
constructed in config.py. When `SECRETS_PROVIDER=vault`, it overwrites the
settings fields named in `VAULT_MANAGED_FIELDS` with values read from Vault,
so the rest of the app keeps reading `settings.SECRET_KEY` etc. without
knowing where the value came from.
"""

from __future__ import annotations

import abc
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from app.core.config import Settings

logger = structlog.get_logger()

try:
    import hvac
except ImportError:
    hvac = None

# Settings fields eligible for Vault override, and the key each is stored
# under in the Vault KV secret. Anything not listed here always comes from
# the environment, even when the Vault provider is active.
VAULT_MANAGED_FIELDS: dict[str, str] = {
    "SECRET_KEY": "secret_key",
    "SECRET_KEY_PREVIOUS": "secret_key_previous",
    # Data-at-rest encryption key, rotated on the same two-slot pattern as
    # SECRET_KEY: write with the current key, keep the previous one readable
    # until every encrypted column has been re-encrypted.
    "ENCRYPTION_KEY": "encryption_key",
    "ENCRYPTION_KEY_PREVIOUS": "encryption_key_previous",
    "JWT_PRIVATE_KEY": "jwt_private_key",
    "JWT_PUBLIC_KEY": "jwt_public_key",
    "JWT_PUBLIC_KEY_PREVIOUS": "jwt_public_key_previous",
    "DATABASE_URL": "database_url",
    "MINIO_SECRET_KEY": "minio_secret_key",
    "SMTP_PASSWORD": "smtp_password",
    "STRIPE_API_KEY": "stripe_api_key",
    "STRIPE_WEBHOOK_SECRET": "stripe_webhook_secret",
    "LANGFUSE_SECRET_KEY": "langfuse_secret_key",
}


class SecretsProviderError(RuntimeError):
    """Raised when a configured secrets provider cannot be initialized or read."""


class SecretsProvider(abc.ABC):
    @abc.abstractmethod
    def get_secret(self, key: str) -> str | None:
        """Return the current value for `key`, or None if not present."""


class EnvSecretsProvider(SecretsProvider):
    """No-op provider: values already came from the environment via pydantic-settings."""

    def get_secret(self, key: str) -> str | None:
        return None


class VaultSecretsProvider(SecretsProvider):
    """
    Reads secrets from a HashiCorp Vault KV v2 mount. Fetches the whole
    secret path once (KV v2 returns all keys in one call) and caches it for
    the process lifetime; call `refresh()` to re-read after a rotation.
    """

    def __init__(
        self,
        url: str,
        token: str,
        mount_point: str = "secret",
        path: str = "openrag/backend",
        namespace: str | None = None,
    ) -> None:
        if hvac is None:
            raise SecretsProviderError(
                "SECRETS_PROVIDER=vault requires the 'hvac' package. "
                "Install it with: pip install hvac"
            )
        self._mount_point = mount_point
        self._path = path
        self._client = hvac.Client(url=url, token=token, namespace=namespace)
        self._cache: dict[str, str] = {}
        self.refresh()

    def refresh(self) -> None:
        """Re-read the secret path from Vault. Call this after rotating a secret."""
        if not self._client.is_authenticated():
            raise SecretsProviderError(
                f"Vault authentication failed for {self._client.url!r}"
            )
        try:
            response = self._client.secrets.kv.v2.read_secret_version(
                path=self._path,
                mount_point=self._mount_point,
                raise_on_deleted_version=True,
            )
            self._cache = dict(response["data"]["data"])
            logger.info(
                "Loaded secrets from Vault",
                mount_point=self._mount_point,
                path=self._path,
                keys=sorted(self._cache.keys()),
            )
        except Exception as e:
            raise SecretsProviderError(f"Failed to read secrets from Vault: {e}") from e

    def get_secret(self, key: str) -> str | None:
        return self._cache.get(key)


def build_secrets_provider(raw_settings: Any) -> SecretsProvider:
    """Construct the configured provider from already-loaded (env) settings."""
    if raw_settings.SECRETS_PROVIDER == "vault":
        if not raw_settings.VAULT_ADDR or not raw_settings.VAULT_TOKEN:
            raise SecretsProviderError(
                "SECRETS_PROVIDER=vault requires VAULT_ADDR and VAULT_TOKEN to be set"
            )
        return VaultSecretsProvider(
            url=raw_settings.VAULT_ADDR,
            token=raw_settings.VAULT_TOKEN,
            mount_point=raw_settings.VAULT_KV_MOUNT,
            path=raw_settings.VAULT_SECRET_PATH,
            namespace=raw_settings.VAULT_NAMESPACE,
        )
    return EnvSecretsProvider()


def bootstrap_secrets(settings: "Settings") -> "Settings":
    """
    Overwrite Vault-managed fields on `settings` in place, if a Vault
    secret exists for them. Fields with no corresponding Vault entry keep
    their environment-sourced value — Vault only needs to hold the secrets
    an operator has actually migrated.
    """
    if settings.SECRETS_PROVIDER == "env":
        return settings

    provider = build_secrets_provider(settings)
    overridden = []
    for field_name, vault_key in VAULT_MANAGED_FIELDS.items():
        value = provider.get_secret(vault_key)
        if value is not None:
            setattr(settings, field_name, value)
            overridden.append(field_name)

    if overridden:
        logger.info("Applied Vault secret overrides", fields=overridden)

    # app.models.types builds its Fernet chain from ENCRYPTION_KEY at import
    # time. If Vault supplied a different value, rebuild it so encrypted
    # columns are read/written with the Vault-managed key.
    if {"ENCRYPTION_KEY", "ENCRYPTION_KEY_PREVIOUS"} & set(overridden):
        try:
            from app.models.types import reload_fernet

            reload_fernet()
        except Exception as e:  # pragma: no cover - defensive
            logger.warning("Could not reload encryption keys", error=str(e))

    return settings
