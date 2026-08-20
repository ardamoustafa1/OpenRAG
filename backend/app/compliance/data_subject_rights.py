import structlog
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.compliance.audit_exporter import export_audit_logs
from app.core.db import get_db_session, tenant_session
from app.core.dependencies import get_current_tenant, get_current_user, require_role
from app.models.chat import Conversation, Message
from app.models.log import AuditLog
from app.models.tenant import Tenant
from app.models.user import User

logger = structlog.get_logger()
router = APIRouter(tags=["Compliance & GDPR"])


@router.get("/compliance/my-data")
async def export_my_data(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, object]:
    """KVKK Article 11 / GDPR Right to Portability — every conversation and
    message belonging to the calling user, as JSON. RLS (tenant-scoped, set
    by get_current_user) additionally guarantees this can never cross a
    tenant boundary even if `user.id` were somehow spoofed."""
    conv_result = await db.execute(
        select(Conversation).where(Conversation.user_id == user.id)
    )
    conversations = conv_result.scalars().all()

    msg_result = await db.execute(
        select(Message).where(Message.user_id == user.id)
    )
    messages = msg_result.scalars().all()

    return {
        "user": {
            "id": str(user.id),
            "email": user.email,
            "name": user.name,
            "role": user.role,
            "created_at": user.created_at.isoformat(),
        },
        "conversations": [
            {"id": str(c.id), "title": c.title, "created_at": c.created_at.isoformat()}
            for c in conversations
        ],
        "messages": [
            {
                "id": str(m.id),
                "conversation_id": str(m.conversation_id),
                "role": m.role,
                "content": m.content,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ],
    }


@router.post("/compliance/delete-my-data")
async def delete_my_data(
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    """
    GDPR Right to be Forgotten.
    Hard deletes chat data, pseudonymizes immutable audit logs, deactivates
    the account. The row itself is kept (not hard-deleted) so foreign keys
    from billing/audit history stay valid — `is_active=False` plus scrubbed
    PII fields is the pseudonymization GDPR Art. 17 permits for records with
    an independent legal-retention basis.
    """
    user_id = user.id
    pseudo_email = f"deleted-user-{str(user_id)[:8]}@deleted.invalid"

    async with tenant_session(user.tenant_id) as db:
        try:
            # 1. Pseudonymize audit logs (kept for security/compliance retention).
            await db.execute(
                update(AuditLog).where(AuditLog.user_id == user_id).values(user_id=None)
            )

            # 2. Hard-delete chat content — this is the actual PII payload.
            await db.execute(delete(Message).where(Message.user_id == user_id))
            await db.execute(delete(Conversation).where(Conversation.user_id == user_id))

            # 3. Pseudonymize and deactivate the user record rather than
            # deleting it outright, so `created_by`/audit-log FKs elsewhere
            # stay intact.
            await db.execute(
                update(User)
                .where(User.id == user_id)
                .values(
                    email=pseudo_email,
                    name="Deleted User",
                    hashed_password=None,
                    mfa_secret=None,
                    mfa_recovery_codes=None,
                    sso_provider=None,
                    sso_subject=None,
                    is_active=False,
                )
            )

            await db.commit()

            logger.info("User requested data deletion. Execution successful.", user_id=str(user_id))

            return {
                "status": "success",
                "message": "All personal data has been permanently deleted or pseudonymized.",
            }

        except Exception as e:
            await db.rollback()
            logger.error("Failed to execute Right to be Forgotten", error=str(e))
            raise HTTPException(status_code=500, detail="Data deletion failed") from None


@router.get("/compliance/audit-export")
async def export_tenant_audit_log(
    tenant: Tenant = Depends(get_current_tenant),
    _admin: User = Depends(require_role(["super_admin", "tenant_admin"])),
) -> Response:
    """
    Exports every audit-log entry for the current tenant as a SHA-256-signed
    ZIP, for SOC 2 / regulatory audit requests. Admin-only: this is
    tenant-wide history, not a single user's own data (see /compliance/my-data
    for that).
    """
    zip_bytes, sha256_hash = await export_audit_logs(str(tenant.id))
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="audit_log_{tenant.id}.zip"',
            "X-Content-SHA256": sha256_hash,
        },
    )
