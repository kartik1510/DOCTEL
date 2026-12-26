"""Seed script — populates dev DB with starter data.

Per MTS §7 and Phase 6 §7 (Development Environment).
Sprint 1: no-op (no domain tables yet); Sprint 11+ adds dev-only system
roles and example orgs.
"""

from __future__ import annotations

import asyncio


async def seed_dev_database() -> None:
    """Populate the dev DB with starter data.

    Sprint 1: no-op. The first real seed lands in Sprint 11+ after the
    permissions system has stabilized.
    """
    from docintel_api.kernel.log import configure_logging, get_logger

    configure_logging()
    log = get_logger("docintel.seed")

    log.info("seed_started", note="Sprint 1 — no data to seed yet")
    log.info("seed_completed")


if __name__ == "__main__":
    asyncio.run(seed_dev_database())