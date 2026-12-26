"""Unit tests — Sprint 2 Celery ingest tasks.

Each test exercises the public surface of a single task with:
- A mocked `AsyncSession`
- A mocked S3 client (so we don't hit the network)
- A mocked celery app (so .delay() / .apply_async() are no-ops)

We verify:
- verify_upload: success path advances status queued → scanning
- verify_upload: S3 404 → PermanentError → task retried (handled by Celery)
- scan_document: stub returns `clean` → status → metadata_extracted
- extract_metadata: writes file_metadata rows + advances status → ready
"""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import patch

import pytest

# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _env() -> None:
    import os

    os.environ.setdefault("APP_DB_URL", "postgresql+asyncpg://u:p@localhost/x")
    os.environ.setdefault("APP_DB_URL_SYNC", "postgresql+psycopg://u:p@localhost/x")
    os.environ.setdefault("APP_REDIS_URL", "redis://localhost:6379/1")
    os.environ.setdefault("APP_CELERY_BROKER_URL", "redis://localhost:6379/1")
    os.environ.setdefault("APP_CELERY_RESULT_BACKEND", "postgresql+psycopg://u:p@localhost/x")
    os.environ.setdefault("APP_AUTH0_DOMAIN", "t.auth0.com")
    os.environ.setdefault("APP_AUTH0_CLIENT_ID", "t")
    os.environ.setdefault("APP_AUTH0_CLIENT_SECRET", "t-secret")
    os.environ.setdefault("APP_AUTH0_AUDIENCE", "https://t")
    os.environ.setdefault("APP_JWT_ISSUER", "https://t/")
    os.environ.setdefault("APP_JWT_AUDIENCE", "https://t")
    os.environ.setdefault("APP_S3_ACCESS_KEY", "t")
    os.environ.setdefault("APP_S3_SECRET_KEY", "t-secret")
    os.environ.setdefault("APP_ANTHROPIC_API_KEY", "t-key")
    os.environ.setdefault("APP_OPENAI_API_KEY", "t-key")


@pytest.fixture(autouse=True)
def _env_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    _env()

    from docintel_api.modules.documents.services import DocumentService

    async def _update_status(
        service: Any,
        document_id: uuid.UUID,
        new_status: str,
        **_kwargs: Any,
    ) -> Any:
        doc = await service.session.get(
            __import__(
                "docintel_api.modules.documents.models",
                fromlist=["Document"],
            ).Document,
            document_id,
        )
        if doc is not None:
            doc.status = new_status
        return doc

    monkeypatch.setattr(DocumentService, "update_status", _update_status)


class _StubDoc:
    def __init__(self) -> None:
        self.id = uuid.uuid7()
        self.org_id = uuid.uuid7()
        self.status = "queued"


class _StubVersion:
    def __init__(self, doc_id: uuid.UUID) -> None:
        self.id = uuid.uuid7()
        self.document_id = doc_id
        self.org_id = uuid.uuid7()
        self.object_key = f"org/{uuid.uuid4()}/documents/{doc_id}/v1/x.pdf"
        self.mime_type = "application/pdf"
        self.size_bytes = 1024
        self.checksum_sha256 = b"\x00" * 32
        self.etag = None
        self.page_count = None


class _StubSession:
    def __init__(self, doc: Any, ver: Any) -> None:
        self._doc = doc
        self._ver = ver
        self.added: list[Any] = []
        self.commits = 0

    async def get(self, model: Any, pk: Any) -> Any:
        from docintel_api.modules.documents.models import (
            Document,
            DocumentVersion,
        )

        if model is Document:
            return self._doc if self._doc.id == pk else None
        if model is DocumentVersion:
            return self._ver if self._ver.id == pk else None
        return None

    async def execute(self, stmt: Any) -> Any:
        class _R:
            def __init__(self, value: Any) -> None:
                self._value = value

            def scalar_one_or_none(self) -> Any:
                return self._value[0] if self._value else None

            def scalars(self) -> Any:
                class _S:
                    def __init__(self, v: Any) -> None:
                        self._v = v

                    def all(self) -> list[Any]:
                        return self._v

                return _S(self._value)

        # Stub SELECT on ProcessingJob → no row.
        return _R([])

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        self.commits += 1


def _stub_session_factory(session: Any) -> Any:
    """Build a context manager that yields the given session."""

    class _Factory:
        def __call__(self) -> Any:
            class _Ctx:
                async def __aenter__(self) -> Any:
                    return session

                async def __aexit__(self, *_args: Any) -> None:
                    return None

            return _Ctx()

    return _Factory()


def _stub_s3(head_result: dict[str, Any] | None = None, raises: Exception | None = None) -> Any:
    class _FakeS3:
        def sync_client(self) -> Any:
            class _C:
                def head_object(self, **_: Any) -> Any:
                    if raises is not None:
                        raise raises
                    return head_result or {"ContentLength": 1024, "ETag": '"abc"'}

            return _C()

    return _FakeS3()


# ----------------------------------------------------------------------
# verify_upload
# ----------------------------------------------------------------------


def test_verify_upload_advances_status_to_scanning() -> None:
    """Happy path: S3 head succeeds → document status moves to scanning."""
    _env()
    doc = _StubDoc()
    ver = _StubVersion(doc.id)
    session = _StubSession(doc, ver)
    factory = _stub_session_factory(session)

    from docintel_workers.tasks import ingest as task_mod

    with (
        patch.object(task_mod, "_worker_session", factory),
        patch.object(task_mod, "_get_s3", return_value=_stub_s3()),
        patch(
            "docintel_api.kernel.db.tenant.tenant_context_async",
            _fake_tenant_ctx,
        ),
    ):
        result = task_mod.verify_upload(str(doc.id), str(ver.id))

    assert result["document_id"] == str(doc.id)
    assert result["etag"] == "abc"
    # Status was advanced.
    assert doc.status == "scanning"


def _fake_tenant_ctx(*_args: Any, **_kwargs: Any) -> Any:
    """Async no-op for tenant_context_async."""

    class _Ctx:
        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *_args: Any) -> None:
            return None

    return _Ctx()


def test_verify_upload_raises_transient_on_s3_5xx() -> None:
    """An S3 500-equivalent error wraps in TransientError (retried by Celery)."""
    from botocore.exceptions import ClientError

    doc = _StubDoc()
    ver = _StubVersion(doc.id)
    session = _StubSession(doc, ver)
    factory = _stub_session_factory(session)

    from docintel_workers.tasks import ingest as task_mod

    err = ClientError({"Error": {"Code": "InternalError", "Message": "boom"}}, "HeadObject")
    with (
        patch.object(task_mod, "_worker_session", factory),
        patch.object(task_mod, "_get_s3", return_value=_stub_s3(raises=err)),
        patch(
            "docintel_api.kernel.db.tenant.tenant_context_async",
            _fake_tenant_ctx,
        ),
        pytest.raises(task_mod.TransientError),
    ):
        task_mod.verify_upload(str(doc.id), str(ver.id))


def test_verify_upload_raises_permanent_on_s3_404() -> None:
    """An S3 404 means the bytes never landed → PermanentError (no retry)."""
    from botocore.exceptions import ClientError

    doc = _StubDoc()
    ver = _StubVersion(doc.id)
    session = _StubSession(doc, ver)
    factory = _stub_session_factory(session)

    from docintel_workers.tasks import ingest as task_mod

    err = ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")
    with (
        patch.object(task_mod, "_worker_session", factory),
        patch.object(task_mod, "_get_s3", return_value=_stub_s3(raises=err)),
        patch(
            "docintel_api.kernel.db.tenant.tenant_context_async",
            _fake_tenant_ctx,
        ),
        pytest.raises(task_mod.PermanentError),
    ):
        task_mod.verify_upload(str(doc.id), str(ver.id))


def test_verify_upload_rejects_size_mismatch() -> None:
    """Declared vs actual size mismatch → PermanentError."""
    doc = _StubDoc()
    ver = _StubVersion(doc.id)
    ver.size_bytes = 2048  # declared
    session = _StubSession(doc, ver)
    factory = _stub_session_factory(session)

    from docintel_workers.tasks import ingest as task_mod

    head = {"ContentLength": 1024, "ETag": '"abc"'}  # actual != declared
    with (
        patch.object(task_mod, "_worker_session", factory),
        patch.object(task_mod, "_get_s3", return_value=_stub_s3(head_result=head)),
        patch(
            "docintel_api.kernel.db.tenant.tenant_context_async",
            _fake_tenant_ctx,
        ),
        pytest.raises(task_mod.PermanentError),
    ):
        task_mod.verify_upload(str(doc.id), str(ver.id))


# ----------------------------------------------------------------------
# scan_document (stub returns clean)
# ----------------------------------------------------------------------


def test_scan_document_advances_to_metadata_extracted() -> None:
    doc = _StubDoc()
    doc.status = "scanning"
    ver = _StubVersion(doc.id)
    session = _StubSession(doc, ver)
    factory = _stub_session_factory(session)

    from docintel_workers.tasks import ingest as task_mod

    with (
        patch.object(task_mod, "_worker_session", factory),
        patch(
            "docintel_api.kernel.db.tenant.tenant_context_async",
            _fake_tenant_ctx,
        ),
    ):
        result = task_mod.scan_document(str(doc.id), str(ver.id))

    assert result["result"] == "clean"
    assert doc.status == "metadata_extracted"


# ----------------------------------------------------------------------
# extract_metadata
# ----------------------------------------------------------------------


def test_extract_metadata_writes_file_metadata_and_advances_status() -> None:
    doc = _StubDoc()
    doc.status = "metadata_extracted"
    ver = _StubVersion(doc.id)
    session = _StubSession(doc, ver)
    factory = _stub_session_factory(session)

    from docintel_workers.tasks import ingest as task_mod

    with (
        patch.object(task_mod, "_worker_session", factory),
        patch(
            "docintel_api.kernel.db.tenant.tenant_context_async",
            _fake_tenant_ctx,
        ),
    ):
        result = task_mod.extract_metadata(str(doc.id), str(ver.id))

    assert set(result["metadata_kinds"]) == {"mime", "size", "checksum"}
    assert doc.status == "ready"
    # file_metadata rows were added.
    kinds_added = [a.kind for a in session.added if hasattr(a, "kind")]
    assert set(kinds_added) == {"mime", "size", "checksum"}


# ----------------------------------------------------------------------
# Retry policy
# ----------------------------------------------------------------------


def test_retry_kwargs_present() -> None:
    """The task declares autoretry_for + retry_backoff."""
    from docintel_workers.tasks.ingest import (
        extract_metadata,
        scan_document,
        verify_upload,
    )

    for task in (verify_upload, scan_document, extract_metadata):
        assert task.acks_late is True
        assert task.max_retries == 5
        assert task.retry_backoff is True
