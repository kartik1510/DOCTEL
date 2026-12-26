"""RBAC module — roles, permissions, resource shares, policy decisions.

Models registered on import.
"""

from docintel_api.modules.rbac.models import (
    PolicyDecision,
    ResourceShare,
    Role,
    RolePermission,
)

__all__ = ["Role", "RolePermission", "ResourceShare", "PolicyDecision"]


def register_routes(app) -> None:
    """Called from main.py at startup.

    Router has prefix /v1/rbac — include without extra prefix.
    """
    from docintel_api.modules.rbac.routes import router

    app.include_router(router)