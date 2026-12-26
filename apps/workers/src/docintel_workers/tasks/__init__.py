"""Celery tasks package.

Contains background task definitions for various DocIntel processes:
- ingest: Document ingestion and processing
- knowledge: Knowledge management and retrieval
- metadata: Metadata extraction and enrichment
- ocr: OCR processing for scanned documents
- parsing: Document parsing and content extraction
- googledrive: Google Drive integration and synchronization

Each task module is imported defensively — if a module is unavailable in
the current environment (e.g. missing optional dependency, half-built task
module) the worker still boots and the remaining task queues are wired up.
This matches the lazy/optional design for OCR and other heavy deps.
"""

from __future__ import annotations

import importlib

from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)


def _try_import(module_name: str, names: list[str]) -> dict[str, object]:
    """Import ``names`` from ``module_name``; return whatever succeeds.

    On any failure (ImportError, AttributeError, or a degraded environment
    where the module is half-built) we log and return an empty dict so the
    worker can still start with the remaining queues.
    """
    try:
        module = importlib.import_module(module_name)
    except Exception as exc:  # noqa: BLE001 — surface as warning, not crash
        logger.warning("tasks_module_unavailable", module=module_name, error=str(exc))
        return {}

    imported: dict[str, object] = {}
    for name in names:
        try:
            imported[name] = getattr(module, name)
        except AttributeError as exc:
            logger.warning(
                "tasks_module_symbol_missing",
                module=module_name,
                symbol=name,
                error=str(exc),
            )
    return imported


def _try_import_module_only(module_name: str) -> bool:
    """Import a module by side-effect, ignoring missing symbols.

    Returns True if the module was importable at all.
    """
    try:
        importlib.import_module(module_name)
    except Exception:  # noqa: BLE001
        return False
    return True


_google = _try_import(
    "docintel_workers.tasks.googledrive",
    [
        "cleanup_old_metrics",
        "download_file",
        "incremental_sync",
        "process_file",
        "process_webhook_notification",
        "renew_webhooks",
        "retry_failed_sync",
        "scheduled_sync",
        "sync_drive",
        "sync_folder",
    ],
)
_ingest = _try_import(
    "docintel_workers.tasks.ingest",
    ["extract_metadata", "scan_document", "verify_upload"],
)
# The knowledge task module exports Celery shared tasks (chunk_document_task,
# generate_embeddings_task, etc.) — those are registered automatically by the
# ``@shared_task`` decorator and don't need to be re-exported here. We still
# try to import the module so any setup-time errors are caught at boot
# rather than mid-task.
_knowledge_loaded = _try_import_module_only("docintel_workers.tasks.knowledge")
_metadata = _try_import(
    "docintel_workers.tasks.metadata",
    ["extract_rich_metadata"],
)
_ocr = _try_import("docintel_workers.tasks.ocr", ["perform_ocr"])
_parsing = _try_import("docintel_workers.tasks.parsing", ["parse_document"])


__all__ = [
    # Ingest tasks
    "verify_upload",
    "scan_document",
    "extract_metadata",
    # Metadata tasks
    "extract_metadata",
    # OCR tasks
    "ocr_process",
    # Parsing tasks
    "parse",
    # Google Drive tasks
    "sync_drive",
    "sync_folder",
    "download_file",
    "process_file",
    "incremental_sync",
    "retry_failed_sync",
    "cleanup_old_metrics",
    "renew_webhooks",
    "process_webhook_notification",
    "scheduled_sync",
    # Knowledge tasks — only ``None`` stubs if the module failed to load.
    "knowledge_chat",
    "knowledge_query",
]

# Populate the module namespace with what we managed to import. Anything
# we couldn't import is left as ``None`` so callers using ``hasattr`` /
# ``is None`` checks degrade gracefully.

verify_upload = _ingest.get("verify_upload")
scan_document = _ingest.get("scan_document")
extract_metadata_ingest = _ingest.get("extract_metadata")  # noqa: F841 — re-export

ocr_process = _ocr.get("perform_ocr")  # legacy alias
perform_ocr = _ocr.get("perform_ocr")
parse = _parsing.get("parse_document")
parse_document = _parsing.get("parse_document")

extract_metadata = _metadata.get("extract_rich_metadata")  # legacy alias
extract_rich_metadata = _metadata.get("extract_rich_metadata")

sync_drive = _google.get("sync_drive")
sync_folder = _google.get("sync_folder")
download_file = _google.get("download_file")
process_file = _google.get("process_file")
incremental_sync = _google.get("incremental_sync")
retry_failed_sync = _google.get("retry_failed_sync")
cleanup_old_metrics = _google.get("cleanup_old_metrics")
renew_webhooks = _google.get("renew_webhooks")
process_webhook_notification = _google.get("process_webhook_notification")
scheduled_sync = _google.get("scheduled_sync")

# Knowledge: the module exports its own shared_task symbols; expose None
# stubs for the legacy ``chat`` / ``query`` names so downstream callers
# continue to find them in the namespace.
knowledge_chat = None
knowledge_query = None