# DocIntel Workers

Celery worker pool implementing the async pipeline per MTS §1.4 and Phase 3.

## Why this exists

Heavy async work (parsing, OCR, embedding, index writes, connector sync, webhooks, notifications, evaluations, cleanup) runs out of the API hot path. This package owns the worker container, task definitions, retry/DLQ, and Beat schedule.

## Layout

```
apps/workers/
├── src/docintel_workers/
│   ├── __init__.py
│   ├── celery_app.py            # Celery factory + config (acks_late, etc.)
│   ├── tasks/                   # task modules per pipeline
│   │   ├── ingest/              # doc.scan, doc.parse, doc.chunk, doc.embed, doc.index
│   │   ├── connectors/          # connector.<provider>.initial_sync, .incremental_sync
│   │   ├── webhooks/
│   │   ├── notifications/
│   │   ├── evals/               # nightly Ragas
│   │   └── maintenance/         # audit.integrity, reconciliation, cleanup
│   └── schedules/               # beat schedules
└── pyproject.toml
```

## Sprint 0 status

- Celery app factory wired.
- `acks_late=True`, `prefetch=1`, `max_retries=5` enforced.
- Health endpoint for `/readyz`.
- DLQ pattern documented; concrete DLQ tables land in Sprint 1 (per Phase 4).

## Which MTS section this implements

- **MTS §1.4** — Celery on Redis.
- **MTS §3.16** — background jobs.
- **MTS §5.2** — reliability (acks_late, DLQ, retries).
- **MTS §6** — engineering rules.
- **MTS §8** — observability.
- **ADR-009** — Celery + Redis choice + hardening.

## Running locally

```bash
cd apps/workers
poetry install
poetry run celery -A docintel_workers.celery_app worker --loglevel=info -Q default
# Or
make worker-dev
```

## Future sprints

- Sprint 1 — DLQ tables, audit mirror writes.
- Sprint 2 — `doc.scan`, `doc.parse` tasks.
- Sprint 5 — `eval` task.
- Sprint 6+ — connector sync tasks.