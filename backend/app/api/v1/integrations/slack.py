import hashlib
import hmac
import json
import time
from typing import Any

import httpx
import structlog
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from app.core.config import settings
from app.llm.agent import agent_service

logger = structlog.get_logger()

router = APIRouter(tags=["Integrations"])


async def verify_slack_signature(request: Request) -> None:
    """Verifies that the webhook request is genuinely from Slack."""
    timestamp = request.headers.get("X-Slack-Request-Timestamp")
    signature = request.headers.get("X-Slack-Signature")

    if not timestamp or not signature:
        raise HTTPException(status_code=400, detail="Missing Slack headers")

    try:
        if abs(time.time() - float(timestamp)) > 60 * 5:
            raise HTTPException(status_code=400, detail="Replay attack detected")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid timestamp") from None

    if not settings.SLACK_SIGNING_SECRET:
        logger.warning("SLACK_SIGNING_SECRET is not configured. Rejecting request.")
        raise HTTPException(status_code=500, detail="Slack integration not configured")

    body = await request.body()
    sig_basestring = f"v0:{timestamp}:{body.decode('utf-8')}"

    my_signature = (
        "v0="
        + hmac.new(
            settings.SLACK_SIGNING_SECRET.encode("utf-8"),
            sig_basestring.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
    )

    if not hmac.compare_digest(my_signature, signature):
        logger.warning("Invalid Slack webhook signature")
        raise HTTPException(status_code=401, detail="Invalid Slack signature")


async def post_to_slack(channel: str, thread_ts: str, text: str) -> None:
    """Posts a message back to a Slack channel/thread."""
    if not settings.SLACK_BOT_TOKEN:
        logger.error("SLACK_BOT_TOKEN is not configured. Cannot send message to Slack.")
        return

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://slack.com/api/chat.postMessage",
                headers={"Authorization": f"Bearer {settings.SLACK_BOT_TOKEN}"},
                json={"channel": channel, "thread_ts": thread_ts, "text": text},
                timeout=10.0,
            )
            response.raise_for_status()
            data = response.json()
            if not data.get("ok"):
                logger.error("Slack API error", error=data.get("error"))
    except Exception as e:
        logger.error("Failed to post message to Slack", error=str(e))


async def process_slack_mention(
    channel: str, user: str, prompt: str, thread_ts: str
) -> None:
    """
    Background task to process the slack mention, run the agent,
    and send the reply back to slack.
    """
    logger.info("Processing slack mention in background", channel=channel, user=user)

    # We simulate gathering the full response since Slack isn't SSE based
    full_response = ""
    session_id = f"{channel}:{thread_ts}"

    try:
        # TODO: resolve the real tenant from `team_id` (needs a Slack
        # workspace -> tenant mapping, not yet built) instead of these
        # hardcoded defaults.
        tenant_settings = {"temperature": 0.1}
        # Local, on-prem default — matches every other call site's fallback
        # (see app/api/v1/chat.py's tenant.settings.get("default_model", ...)).
        # This used to hardcode "gpt-4o-mini", a paid external-API model,
        # which contradicted the platform's 100%-on-prem guarantee.
        model = "qwen2.5-72b"
        messages = [{"role": "user", "content": prompt}]

        async for chunk in agent_service.run_agent_loop(
            model=model,
            messages=messages,
            tenant_settings=tenant_settings,
            session_id=session_id,
        ):
            # Parse SSE data
            if chunk.startswith("data: ") and chunk != "data: [DONE]\n\n":
                try:
                    data = json.loads(chunk[6:])
                    if data.get("type") == "token":
                        full_response += data.get("content", "")
                    elif data.get("type") == "error":
                        full_response += f"\nError: {data.get('content')}"
                except Exception:
                    pass

        logger.info(
            "Finished agent loop for Slack", full_response_length=len(full_response)
        )

        # Post `full_response` back to Slack
        if full_response.strip():
            await post_to_slack(channel, thread_ts, full_response)
        else:
            await post_to_slack(channel, thread_ts, "Üzgünüm, bir yanıt üretemedim.")

    except Exception as e:
        logger.error("Error processing slack mention", error=str(e))
        await post_to_slack(channel, thread_ts, f"Bir hata oluştu: {str(e)}")


@router.post("/slack/events")
async def slack_events(
    request: Request,
    background_tasks: BackgroundTasks,
) -> Any:
    """
    Webhook endpoint for Slack Events API.
    Used for `@OpenRAG` mentions in Slack channels.
    """
    # 1. Verify Request Signature
    await verify_slack_signature(request)

    body = await request.json()

    # 2. Slack URL Verification Challenge
    if body.get("type") == "url_verification":
        return {"challenge": body.get("challenge")}

    # 3. Handle app_mention event
    if body.get("type") == "event_callback":
        event = body.get("event", {})
        if event.get("type") == "app_mention":
            channel = event.get("channel")
            user = event.get("user")
            text = event.get("text", "")

            # The thread_ts is present if it's already a thread, otherwise use ts to start a thread
            thread_ts = event.get("thread_ts") or event.get("ts")

            # Strip the bot mention from the text
            prompt = text.split(" ", 1)[-1] if " " in text else text

            logger.info(
                "Received Slack mention, dispatching background task",
                channel=channel,
                user=user,
            )

            background_tasks.add_task(
                process_slack_mention, channel, user, prompt, thread_ts
            )

            return {"status": "accepted"}

    return {"status": "ok"}
