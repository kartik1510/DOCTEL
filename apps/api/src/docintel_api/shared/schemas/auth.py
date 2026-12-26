"""Auth-context carrier used as the resolved-principal in route dependencies.

Tuple unpacking with type annotations breaks FastAPI's annotation
introspection (`inspect.signature(..., eval_str=True)` recurses through
`typing._caches`). Using a small dataclass avoids that path entirely.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SessionPrincipal:
    """Resolved principal context for a request."""

    user_id: uuid.UUID
    org_id: uuid.UUID
    permissions: frozenset[str]