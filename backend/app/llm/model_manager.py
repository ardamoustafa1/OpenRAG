import httpx
import structlog

from app.models.tenant import Tenant

logger = structlog.get_logger()


class ModelManager:
    """
    Manages tenant access to models and daily token quotas.
    Integrates with Ollama API to preload or unload models dynamically if needed.
    """

    def is_model_allowed(self, tenant: Tenant, model_name: str) -> bool:
        """
        Check whether the tenant's model allowlist permits ``model_name``.

        The two "empty" cases are deliberately distinguished, because they mean
        different things:

        * ``allowed_models`` **absent** — no allowlist has been configured for
          this tenant, so no restriction applies and every model the proxy
          serves is permitted. This is the state every tenant created by
          ``TenantProvisioner`` starts in, so treating it as deny-all would
          lock out all existing tenants.
        * ``allowed_models`` **present but empty** (``[]``) — an administrator
          explicitly configured an allowlist containing nothing, which means
          *no model is permitted*. This is enforced strictly.

        A non-list value is treated as a misconfiguration and denied, so a
        malformed setting fails closed rather than silently allowing everything.
        """
        settings = tenant.settings or {}
        if "allowed_models" not in settings:
            return True

        allowed_models = settings["allowed_models"]
        if not isinstance(allowed_models, (list, tuple, set)):
            logger.warning(
                "Tenant allowed_models is not a list — denying model access",
                tenant_id=str(tenant.id),
                model=model_name,
            )
            return False

        # Explicitly configured allowlist (possibly empty) — strict membership.
        return model_name in allowed_models

    async def check_quota(self, tenant: Tenant, requested_tokens: int) -> bool:
        """
        Check if the tenant has enough token quota remaining for the month.
        Delegates to quota_manager (Redis-backed atomic counters, validated
        against the tenant's billing plan) rather than tracking a second,
        divergent source of truth. Raises HTTPException(429) via
        quota_manager if the tenant has already exceeded their limit.
        """
        from app.services.quota_manager import quota_manager

        status = await quota_manager.check_quota(str(tenant.id), "tokens")
        if status.limit == -1:
            return True
        return (status.used + requested_tokens) <= status.limit

    async def preload_ollama_model(self, model_name: str) -> None:
        """
        Send a blank request to Ollama to load the model into VRAM before the user starts chatting.
        Ollama keeps models in memory for 5 minutes by default.
        """
        try:
            async with httpx.AsyncClient() as client:
                await client.post(
                    "http://ollama:11434/api/generate",
                    json={"model": model_name, "keep_alive": "5m"},
                )
            logger.info(f"Preloaded Ollama model: {model_name}")
        except Exception as e:
            logger.error(f"Failed to preload model {model_name}", error=str(e))


model_manager = ModelManager()
