import ast
import asyncio
import operator
from abc import ABC, abstractmethod
from typing import Any, Dict


class BaseTool(ABC):
    """
    Base interface for all Agent tools.
    """

    name: str
    description: str

    @abstractmethod
    def get_input_schema(self) -> Dict[str, Any]:
        """Returns the JSON schema for the tool's inputs."""
        pass

    @abstractmethod
    async def run(self, **kwargs: Any) -> str:
        """Executes the tool with the provided arguments and returns a string result."""
        pass


class CalculatorTool(BaseTool):
    name = "calculator"
    description = "Useful for performing mathematical calculations. Input should be a mathematical expression."

    def get_input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "The mathematical expression to evaluate (e.g., '2 + 2 * 3')",
                }
            },
            "required": ["expression"],
        }

    async def run(self, expression: str, **kwargs: Any) -> str:  # type: ignore[override]
        def _sync_eval() -> str:
            # Safe evaluation using AST
            allowed_operators = {
                ast.Add: operator.add,
                ast.Sub: operator.sub,
                ast.Mult: operator.mul,
                ast.Div: operator.truediv,
                ast.Pow: operator.pow,
                ast.BitXor: operator.xor,
                ast.USub: operator.neg,
            }

            def evaluate(node):
                if isinstance(node, ast.Num):  # <number>
                    return node.n
                elif isinstance(node, ast.BinOp):  # <left> <operator> <right>
                    left_val = evaluate(node.left)
                    right_val = evaluate(node.right)
                    # Mitigate CPU DoS via huge exponents
                    if isinstance(node.op, ast.Pow):
                        if abs(left_val) > 10000 or abs(right_val) > 10000:
                            raise ValueError("Exponents too large for safe evaluation.")
                    return allowed_operators[type(node.op)](left_val, right_val)
                elif isinstance(node, ast.UnaryOp):  # <operator> <operand> e.g., -1
                    return allowed_operators[type(node.op)](evaluate(node.operand))
                else:
                    raise TypeError(f"Unsupported operation: {type(node)}")

            node = ast.parse(expression, mode="eval").body
            return str(evaluate(node))

        try:
            return await asyncio.wait_for(asyncio.to_thread(_sync_eval), timeout=2.0)
        except ZeroDivisionError:
            return "Error: Division by zero is not allowed."
        except asyncio.TimeoutError:
            return "Error: Expression evaluation timed out."
        except Exception as e:
            return f"Error evaluating expression: {str(e)}"


class KnowledgeSearchTool(BaseTool):
    """
    Gives the agent a second, on-demand retrieval pass over the tenant's
    knowledge base — distinct from the always-on RAG context already
    injected into every chat turn. Useful when the model decides, mid-answer,
    that it needs to look something else up (a different term, a follow-up
    fact) rather than being limited to whatever was retrieved up front.

    Bound to one tenant/collection set at construction time — a fresh
    instance is built per request (see app.api.v1.chat), never shared across
    requests, since the search scope is caller-specific.
    """

    name = "search_knowledge_base"
    description = (
        "Search the tenant's document knowledge base for information relevant "
        "to a query. Use this when you need to look up something not already "
        "covered by the context provided to you."
    )

    def __init__(self, tenant_id: str, collection_id: str | None, collection_ids: list[str] | None):
        self.tenant_id = tenant_id
        self.collection_id = collection_id
        self.collection_ids = collection_ids

    def get_input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query, in the user's own words.",
                }
            },
            "required": ["query"],
        }

    async def run(self, query: str, **kwargs: Any) -> str:  # type: ignore[override]
        from app.rag.retrieval import retriever

        try:
            if self.collection_ids:
                results = await retriever.retrieve_multi(
                    query=query, tenant_id=self.tenant_id, collection_ids=self.collection_ids
                )
            elif self.collection_id:
                results = await retriever.retrieve(
                    query=query, tenant_id=self.tenant_id, collection_id=self.collection_id
                )
            else:
                return "Error: no knowledge base collection is selected for this conversation."
        except Exception as e:
            return f"Error: knowledge base search failed: {str(e)}"

        if not results:
            return "No relevant results found in the knowledge base."

        top = results[:5]
        formatted = "\n\n".join(
            f"[{i + 1}] {r['payload'].get('text', '')[:800]}" for i, r in enumerate(top)
        )
        return formatted
