"""Orgs module — Organization, Workspace, Folder, Membership, Invitation.

Models registered on import.
"""

from docintel_api.modules.orgs.models import (
    Folder,
    Organization,
    UserInvitation,
    UserMembership,
    Workspace,
)

__all__ = [
    "Organization",
    "Workspace",
    "Folder",
    "UserMembership",
    "UserInvitation",
]


def register_routes(app) -> None:
    """Called from main.py at startup.

    Routes are not prefixed at router-level; we mount under /v1/ here.
    """
    from docintel_api.modules.orgs.routes import router

    app.include_router(router, prefix="/v1")