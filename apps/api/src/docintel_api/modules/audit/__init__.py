"""Audit module — hash-chained append-only log, anchors.

Models registered on import.
"""

from docintel_api.modules.audit.models import AuditLog, AuditLogAnchor

__all__ = ["AuditLog", "AuditLogAnchor"]


def register_routes(app) -> None:
    """Called from main.py at startup.

    Router has prefix /v1/audit — include without extra prefix.
    """
    from docintel_api.modules.audit.routes import router

    app.include_router(router)