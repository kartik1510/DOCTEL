"""Documents module — bounded context (Phase 4 §3.3, Phase 7 §1.5).

Models registered on import so Base.metadata sees them.
"""

from docintel_api.modules.documents.models import (
    DOCUMENT_STATES,
    Document,
    DocumentStatusEvent,
    DocumentVersion,
)

__all__ = [
    "DOCUMENT_STATES",
    "Document",
    "DocumentStatusEvent",
    "DocumentVersion",
]


def register_routes(app) -> None:
    """Called from main.py at startup.

    The router's prefix is /v1/documents; we include without an extra prefix
    to avoid /v1/v1/documents/...
    """
    from docintel_api.modules.documents.routes import router

    app.include_router(router)