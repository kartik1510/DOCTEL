"""Knowledge Indexing Module.

Sprint 4: Chunking, embedding, and search indexing capabilities.
"""

# Import models to register them with SQLAlchemy
from docintel_api.modules.knowledge import models  # noqa: F401
from docintel_api.modules.knowledge.routes import indexing_router  # noqa: F401

__all__ = ["models", "indexing_router"]