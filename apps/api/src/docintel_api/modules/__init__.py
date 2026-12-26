"""Modules package — bounded contexts.

Importing this package registers every model with Base.metadata so Alembic
autogenerate sees the full schema.

Sprint 1: identity, orgs, rbac, audit.
Sprint 2: + documents, ingest.
Sprint 3: + parsing.
Sprint 4: + knowledge.
"""

from docintel_api.modules import admin, ai, audit, documents, identity, ingest, knowledge, orgs, parsing, rbac  # noqa: F401

__all__ = ["admin", "ai", "audit", "documents", "identity", "ingest", "knowledge", "orgs", "parsing", "rbac"]