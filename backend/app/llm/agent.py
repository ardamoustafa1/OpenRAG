import json
import re
from typing import Any, AsyncGenerator, Dict, List, Optional

import structlog
from litellm import acompletion

try:
    # Langfuse v3 exports the decorator at package level.
    from langfuse import observe
except ImportError:  # pragma: no cover - compatibility with Langfuse v2
    from langfuse.decorators import observe
from redis.asyncio import Redis

from app.core.config import settings
from app.tools.base import BaseTool, CalculatorTool

logger = structlog.get_logger()


def parse_json_safely(arguments: str) -> dict[str, Any]:
    """Safely parse JSON, handling common LLM markdown artifacts."""
    text = arguments.strip()
    if text.startswith("```"):
        match = re.search(r"```(?:json)?(.*?)```", text, re.DOTALL)
        if match:
            text = match.group(1).strip()
    return dict(json.loads(text))


class AgentService:
    """
    Handles ReAct-style agentic loops and tool execution.
    """

    def __init__(self) -> None:
        self.available_tools: Dict[str, BaseTool] = {}
        # We instantiate a Redis client for agent state
        self.redis: Redis[Any] = Redis.from_url(
            settings.REDIS_URL, decode_responses=True
        )

    def register_tool(self, tool: BaseTool) -> None:
        self.available_tools[tool.name] = tool

    def get_litellm_tools(
        self, tools: Optional[Dict[str, BaseTool]] = None
    ) -> List[Dict[str, Any]]:
        """Formats registered tools for LiteLLM / OpenAI schema."""
        result: List[Dict[str, Any]] = []
        for _name, tool in (tools or self.available_tools).items():
            result.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.get_input_schema(),
                    },
                }
            )
        return result

    @observe(as_type="generation")  # type: ignore
    async def execute_tool(
        self, name: str, arguments: str, tools: Optional[Dict[str, BaseTool]] = None
    ) -> str:
        """Executes a specific tool by name."""
        tools = tools or self.available_tools
        if name not in tools:
            return f"Error: Tool '{name}' not found."

        tool = tools[name]
        try:
            kwargs = parse_json_safely(arguments)
            logger.info("Executing tool", tool=name, kwargs=kwargs)
            result = await tool.run(**kwargs)
            return result
        except json.JSONDecodeError:
            return "Error: Invalid JSON arguments provided to tool. Ensure you return valid JSON."
        except Exception as e:
            logger.error("Tool execution failed", tool=name, error=str(e))
            return f"Error: Tool execution failed: {str(e)}"

    @observe()  # type: ignore
    async def run_agent_loop(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        tenant_settings: dict[str, Any],
        session_id: Optional[str] = None,
        max_iterations: int = 5,
        extra_tools: Optional[List[BaseTool]] = None,
    ) -> AsyncGenerator[str, None]:
        """
        Runs the agentic loop, invoking tools if the LLM requests them.
        Manages memory via Redis if session_id is provided.

        `extra_tools` are merged with the globally registered tools for just
        this call — used for request-scoped tools (e.g. a knowledge-base
        search bound to the caller's tenant/collection) that can't safely
        live in the shared `self.available_tools` singleton.
        """
        tools_map = dict(self.available_tools)
        for tool in extra_tools or []:
            tools_map[tool.name] = tool
        litellm_tools = self.get_litellm_tools(tools_map)

        # 1. Load historical state if available
        history_key = f"agent:session:{session_id}" if session_id else None
        current_messages = list(messages)

        if history_key:
            try:
                saved_history = await self.redis.get(history_key)
                if saved_history:
                    past_messages = json.loads(str(saved_history))
                    if current_messages and current_messages[0].get("role") == "system":
                        current_messages = (
                            [current_messages[0]] + past_messages + current_messages[1:]
                        )
                    else:
                        current_messages = past_messages + current_messages
            except Exception as e:
                logger.error("Failed to load agent history", error=str(e))

        for _iteration in range(max_iterations):
            response = await acompletion(
                model=model,
                messages=current_messages,
                tools=litellm_tools if litellm_tools else None,
                tool_choice="auto" if litellm_tools else "none",
                temperature=tenant_settings.get("temperature", 0.1),
            )

            msg = response.choices[0].message

            if msg.tool_calls:
                current_messages.append(msg.model_dump())
                for tool_call in msg.tool_calls:
                    # Notify UI that a tool is being used
                    yield f"data: {json.dumps({'type': 'tool_call', 'tool': tool_call.function.name})}\n\n"

                    result = await self.execute_tool(
                        name=tool_call.function.name,
                        arguments=tool_call.function.arguments,
                        tools=tools_map,
                    )

                    # Append tool result to context
                    current_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "name": tool_call.function.name,
                            "content": result,
                        }
                    )
                # Loop continues to next iteration so LLM can read the tool output
            else:
                # No tool calls, meaning the LLM has decided to answer.
                stream_response = await acompletion(
                    model=model,
                    messages=current_messages,
                    stream=True,
                    temperature=tenant_settings.get("temperature", 0.1),
                )

                final_assistant_message = ""
                async for chunk in stream_response:
                    delta = chunk.choices[0].delta
                    if delta.content:
                        final_assistant_message += delta.content
                        yield f"data: {json.dumps({'type': 'token', 'content': delta.content})}\n\n"

                # Append the final assistant message to context so it can be saved
                current_messages.append(
                    {"role": "assistant", "content": final_assistant_message}
                )

                yield "data: [DONE]\n\n"
                break
        else:
            # If max iterations hit and loop didn't break
            yield f"data: {json.dumps({'type': 'error', 'content': 'Agent max iterations reached. Please try simplifying your request.'})}\n\n"
            yield "data: [DONE]\n\n"

        # Save the updated history back to Redis
        if history_key:
            try:
                # Save everything except the system prompt to avoid duplicating it
                history_to_save = [
                    m for m in current_messages if m.get("role") != "system"
                ]
                # Limit history to last 50 messages to prevent context overflow
                history_to_save = history_to_save[-50:]

                await self.redis.set(
                    history_key, json.dumps(history_to_save), ex=86400
                )  # 24h TTL
            except Exception as e:
                logger.error("Failed to save agent history", error=str(e))


agent_service = AgentService()

# Register default tools
agent_service.register_tool(CalculatorTool())
