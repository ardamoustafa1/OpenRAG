import datetime

import structlog
from sqlalchemy import delete, select

from app.core.config import settings
from app.core.db import async_session_factory, tenant_session
from app.models.chat import Message
from app.models.log import AuditLog
from app.models.tenant import Tenant

logger = structlog.get_logger()


def _message_retention_days(tenant: Tenant) -> int:
    """
    Per-tenant override of DATA_RETENTION_MESSAGE_DAYS, read from
    tenant.settings.data_retention.message_retention_days (set via
    PATCH /admin/settings). Falls back to the global default when unset or
    invalid — a malformed override must never silently disable retention.
    """
    override = (tenant.settings or {}).get("data_retention", {})
    value = override.get("message_retention_days") if isinstance(override, dict) else None
    if isinstance(value, int) and value > 0:
        return value
    return settings.DATA_RETENTION_MESSAGE_DAYS


async def enforce_retention_policies() -> None:
    """
    Cron job triggered by Celery Beat.
    Hard deletes data older than tenant-specific or legal thresholds.
    """
    logger.info("Starting Data Retention Policy Enforcement")

    now = datetime.datetime.now(datetime.timezone.utc)

    # `messages` is under fail-closed RLS, so a single cross-tenant DELETE
    # would silently match zero rows. Sweep tenant by tenant instead, with the
    # tenant context set for each pass — this also lets each tenant use its
    # own retention_days override.
    async with async_session_factory() as db:
        tenants = (await db.execute(select(Tenant))).scalars().all()

    deleted_messages = 0
    for tenant in tenants:
        cutoff = now - datetime.timedelta(days=_message_retention_days(tenant))
        async with tenant_session(tenant.id) as tdb:
            res = await tdb.execute(
                delete(Message).where(Message.created_at < cutoff)
            )
            deleted_messages += getattr(res, "rowcount", 0) or 0
    logger.info(f"Deleted {deleted_messages} messages past their retention window.")

    # Audit logs are intentionally NOT tenant-scoped by RLS (they are an
    # append-only compliance record, and not tenant-overridable for the same
    # reason), so this stays a single global sweep.
    audit_cutoff = now - datetime.timedelta(days=settings.DATA_RETENTION_AUDIT_LOG_DAYS)
    async with async_session_factory() as db:
        res2 = await db.execute(delete(AuditLog).where(AuditLog.created_at < audit_cutoff))
        logger.info(
            f"Deleted {getattr(res2, 'rowcount', 0)} audit logs past the retention window."
        )
        await db.commit()
