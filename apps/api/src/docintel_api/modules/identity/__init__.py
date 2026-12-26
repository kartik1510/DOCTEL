"""Identity module — users, identities, sessions.

Models registered on import so Base.metadata sees them.
Implements Phase 4 §3.1.4-5, §3.1.8.
"""

from docintel_api.modules.identity.models import Session, User, UserIdentity

__all__ = ["User", "UserIdentity", "Session"]


def register_routes(app) -> None:
    """Called from main.py at startup.

    The router's prefix is /v1/auth (defined in routes.py); we include
    without an extra prefix to avoid /v1/v1/auth/...
    """
    from docintel_api.modules.identity.routes import router

    app.include_router(router)