"""SAML 2.0 Service Provider built on python3-saml (onelogin.saml2).

Multi-tenant: every call takes the tenant's own `saml_config` (stored in
`Tenant.settings["saml_config"]`) and builds a per-request SP/IdP settings
object from it, rather than relying on a process-wide config file.

SECURITY: this module must never fabricate an identity. If a tenant has no
SAML configuration, or the assertion fails signature/condition validation,
the call raises — it does NOT fall back to a default user or a default group.
An SSO layer that returns a plausible-looking identity on failure is worse
than no SSO at all, because every caller downstream trusts it.
"""

from typing import Any

from fastapi import Request

try:  # pragma: no cover - import guard
    from onelogin.saml2.auth import OneLogin_Saml2_Auth
    from onelogin.saml2.settings import OneLogin_Saml2_Settings
except ImportError:  # pragma: no cover - optional dependency
    OneLogin_Saml2_Auth = None  # type: ignore[assignment, misc]
    OneLogin_Saml2_Settings = None  # type: ignore[assignment, misc]


class SAMLNotConfiguredError(RuntimeError):
    """Raised when a tenant has no usable SAML configuration."""


class SAMLAuthenticationError(RuntimeError):
    """Raised when a SAMLResponse is missing, invalid, or unauthenticated."""


# Keys the tenant's saml_config must provide for the SP to function at all.
REQUIRED_CONFIG_KEYS = ("sp", "idp")


class SAMLService:
    """SAML 2.0 integration via python3-saml."""

    def _require_library(self) -> None:
        if OneLogin_Saml2_Auth is None or OneLogin_Saml2_Settings is None:
            raise SAMLNotConfiguredError(
                "SAML support requires the 'python3-saml' package (and its "
                "xmlsec/libxml2 system libraries). Install it with: "
                "pip install python3-saml"
            )

    def _extract_config(self, tenant_settings: dict[str, Any]) -> dict[str, Any]:
        """Pull and validate the tenant's SAML config out of Tenant.settings."""
        config = (tenant_settings or {}).get("saml_config") or {}
        if not isinstance(config, dict) or not config:
            raise SAMLNotConfiguredError(
                "SAML is not configured for this tenant. Set "
                "tenant.settings['saml_config'] with 'sp' and 'idp' sections "
                "(python3-saml settings format)."
            )
        missing = [k for k in REQUIRED_CONFIG_KEYS if not config.get(k)]
        if missing:
            raise SAMLNotConfiguredError(
                f"Tenant SAML config is missing required section(s): "
                f"{', '.join(missing)}"
            )
        return config

    def _prepare_fastapi_request(
        self, request: Request, form_data: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Convert a FastAPI Request into the dict python3-saml expects."""
        is_https = request.url.scheme == "https"
        return {
            "https": "on" if is_https else "off",
            "http_host": request.url.hostname or request.headers.get("host", ""),
            "server_port": str(request.url.port or (443 if is_https else 80)),
            "script_name": request.url.path,
            "path_info": request.url.path,
            "get_data": dict(request.query_params),
            "post_data": dict(form_data or {}),
        }

    def get_settings(self, tenant_settings: dict[str, Any]) -> Any:
        """Build a OneLogin_Saml2_Settings object for this tenant."""
        self._require_library()
        config = self._extract_config(tenant_settings)
        return OneLogin_Saml2_Settings(settings=config, sp_validation_only=False)

    def _build_auth(
        self,
        request: Request,
        tenant_settings: dict[str, Any],
        form_data: dict[str, Any] | None = None,
    ) -> Any:
        self._require_library()
        config = self._extract_config(tenant_settings)
        req = self._prepare_fastapi_request(request, form_data)
        return OneLogin_Saml2_Auth(req, old_settings=config)

    async def generate_metadata(self, tenant_settings: dict[str, Any]) -> str:
        """Generate SP XML metadata for the IdP to consume."""
        saml_settings = self.get_settings(tenant_settings)
        metadata = saml_settings.get_sp_metadata()
        errors = saml_settings.validate_metadata(metadata)
        if errors:
            raise SAMLNotConfiguredError(
                f"Generated SP metadata is invalid: {', '.join(errors)}"
            )
        return (
            metadata.decode("utf-8") if isinstance(metadata, bytes) else str(metadata)
        )

    async def generate_login_url(
        self,
        request: Request,
        tenant_settings: dict[str, Any],
        relay_state: str | None = None,
    ) -> str:
        """Build the IdP SSO redirect URL (SP-initiated login)."""
        auth = self._build_auth(request, tenant_settings)
        return str(auth.login(return_to=relay_state))

    async def consume_assertion(
        self,
        request: Request,
        form_data: dict[str, Any],
        tenant_settings: dict[str, Any],
    ) -> tuple[dict[str, Any], str]:
        """Process the SAMLResponse posted to the ACS endpoint.

        Returns `(attributes, name_id)` ONLY for an assertion that python3-saml
        has fully validated (signature, conditions, audience, destination,
        replay). Any failure raises SAMLAuthenticationError.
        """
        if not (form_data or {}).get("SAMLResponse"):
            raise SAMLAuthenticationError("No SAMLResponse present in the request")

        auth = self._build_auth(request, tenant_settings, form_data)
        auth.process_response()

        errors = auth.get_errors()
        if errors:
            raise SAMLAuthenticationError(
                f"SAML assertion validation failed: {', '.join(errors)}: "
                f"{auth.get_last_error_reason()}"
            )
        if not auth.is_authenticated():
            raise SAMLAuthenticationError("SAML assertion is not authenticated")

        name_id = auth.get_nameid()
        if not name_id:
            raise SAMLAuthenticationError("SAML assertion carries no NameID")

        return auth.get_attributes(), name_id


saml_service = SAMLService()
