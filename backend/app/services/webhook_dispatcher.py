from typing import Any

import structlog
from sqlalchemy import select

logger = structlog.get_logger()


class WebhookDispatcherService:
    async def dispatch_event(
        self, tenant_id: str, event_type: str, payload: dict[str, Any]
    ) -> int:
        """
        Looks up registered, active webhooks for the tenant that subscribe to
        `event_type`, and enqueues each one as a Celery `send_webhook`
        delivery task. Returns the number of deliveries enqueued.
        """
        from app.core.db import tenant_session
        from app.models.webhook import Webhook
        from app.workers.webhook_sender import send_webhook

        logger.info(
            "Dispatching webhook event", tenant_id=tenant_id, event_type=event_type
        )

        # RLS on `webhooks` is fail-closed — a session without the tenant GUC
        # set would silently see zero rows regardless of this WHERE clause.
        async with tenant_session(tenant_id) as db:
            result = await db.execute(
                select(Webhook).where(
                    Webhook.tenant_id == tenant_id,
                    Webhook.is_active.is_(True),
                )
            )
            matches = [wh for wh in result.scalars().all() if event_type in wh.events]

        if not matches:
            logger.info(
                "No active webhooks registered for event",
                tenant_id=tenant_id,
                event_type=event_type,
            )
            return 0

        for wh in matches:
            send_webhook.delay(
                webhook_id=str(wh.id),
                event_type=event_type,
                payload=payload,
                url=wh.url,
                secret=wh.secret,
            )

        return len(matches)


webhook_dispatcher = WebhookDispatcherService()
