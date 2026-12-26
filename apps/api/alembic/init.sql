-- DocIntel — Postgres initialization for local dev
-- Implements Phase 4 (Database Architecture): extensions required.
-- Loaded into Postgres at first container boot via /docker-entrypoint-initdb.d.

-- Extensions needed by Phase 4 design.
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- RLS policies in later migrations grant access to these application roles.
-- PostgreSQL requires a referenced role to exist when CREATE POLICY runs.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        CREATE ROLE service_role NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_account') THEN
        CREATE ROLE service_account NOLOGIN;
    END IF;
END
$$;

-- pgvector — vector embeddings + ANN (HNSW index).
-- Comes from the pgvector/pgvector image; double-checking ensures idempotent init.
CREATE EXTENSION IF NOT EXISTS vector;

-- Optional: citext for case-insensitive emails (cheap).
CREATE EXTENSION IF NOT EXISTS citext;

-- Langfuse uses its own database; create it if not present.
-- (Idempotent thanks to IF NOT EXISTS.)
SELECT 'CREATE DATABASE langfuse'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'langfuse')\gexec