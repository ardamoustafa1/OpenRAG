from .client import API_V1_PREFIX, OpenRAGClient
from .exceptions import (
    OpenRAGAPIError,
    OpenRAGAuthError,
    OpenRAGConnectionError,
    OpenRAGError,
    OpenRAGNotFoundError,
    OpenRAGRateLimitError,
    OpenRAGServerError,
    OpenRAGValidationError,
)

__version__ = "0.2.0"

__all__ = [
    "API_V1_PREFIX",
    "OpenRAGClient",
    "OpenRAGError",
    "OpenRAGAPIError",
    "OpenRAGAuthError",
    "OpenRAGConnectionError",
    "OpenRAGNotFoundError",
    "OpenRAGRateLimitError",
    "OpenRAGServerError",
    "OpenRAGValidationError",
    "__version__",
]
