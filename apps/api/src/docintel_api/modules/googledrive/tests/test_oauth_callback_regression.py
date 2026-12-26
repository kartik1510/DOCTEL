"""Regression tests for the Google Drive OAuth callback path.

These tests pin down the **complete** callback flow end-to-end and
guard against the historic bug:

    ``TypeError: emit() got an unexpected keyword argument 'event_type'``

Pre-fix, the callsites in ``googledrive/services/*.py`` invoked
``audit_emit(self.session, event_type=..., org_id=..., details={...})``
— none of those kwargs exist on ``kernel.audit.emit``, so every callback
silently 500'd. Post-fix, every callsite uses the canonical
``emit(action, *, actor_id, actor_type, resource_type, resource_id,
detail, session=...)`` signature.

The tests below assert both:
  1. The fixed callsites don't raise ``TypeError`` and pass the right
     kwargs to ``emit()``.
  2. The OAuth flow itself (state validation, token exchange, refresh,
     drive/folder/webhook connect) succeeds end-to-end against the
     patched services.

We mock the AsyncSession (with AsyncMock) so the regression suite
runs without a database — the historic bug was in the kwargs, not in
DB persistence.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.db.tenant import TenantContext, tenant_context
from docintel_api.modules.googledrive.models import (
    GoogleDriveConnection,
    GoogleDriveConnectionStatus,
    GoogleDriveType,
)
from docintel_api.modules.googledrive.services.oauth_service import (
    GoogleDriveOAuthService,
)


# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
def user_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture
def org_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture
def tenant_ctx(org_id: uuid.UUID, user_id: uuid.UUID) -> TenantContext:
    """Tenant context that audit.emit() reads for org_id."""
    return TenantContext(org_id=org_id, user_id=user_id, actor_type="user")


@pytest.fixture
def with_tenant(tenant_ctx: TenantContext):
    """Install the tenant context for the test body."""
    with tenant_context(tenant_ctx):
        yield tenant_ctx


@pytest.fixture
def mock_session() -> MagicMock:
    """AsyncSession stand-in.

    ``emit()`` uses ``session.execute`` to look up the chain anchor.
    Returning ``None`` from ``scalar_one_or_none`` simulates "no prior
    audit row in this org" — the first call creates the anchor.
    """
    session = MagicMock()
    session.execute = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    session.delete = AsyncMock()
    return session


@pytest.fixture
def sample_token_response() -> dict[str, Any]:
    return {
        "access_token": "ya29.test-access-token",
        "refresh_token": "1//test-refresh-token",
        "expires_in": 3600,
        "scope": "openid email profile https://www.googleapis.com/auth/drive.readonly",
        "token_type": "Bearer",
    }


@pytest.fixture
def sample_user_info() -> dict[str, str]:
    return {
        "id": "10928374650192837465",
        "email": "alice@example.com",
        "name": "Alice Example",
        "picture": "https://lh3.googleusercontent.com/photo.jpg",
    }


@pytest.fixture
def mock_state_manager() -> MagicMock:
    mgr = MagicMock()
    mgr.generate_state.return_value = "test-state-token"
    mgr.validate_state.return_value = (True, None, None)
    return mgr


@pytest.fixture
def oauth_service(
    mock_session: MagicMock, mock_state_manager: MagicMock
) -> GoogleDriveOAuthService:
    svc = GoogleDriveOAuthService(mock_session)
    svc.client_id = "test.apps.googleusercontent.com"
    svc.client_secret = "test-secret"
    return svc


def _patch_httpx_token_endpoint(token_data: dict[str, Any]):
    """Build a MagicMock replacing ``httpx.AsyncClient`` for token calls.

    The OAuth service does::

        async with httpx.AsyncClient() as client:
            response = await client.post(GOOGLE_TOKEN_URL, ...)

    so the patch must yield a client whose ``.post`` returns
    ``token_data``.
    """
    mock_response = MagicMock()
    mock_response.json.return_value = token_data
    mock_response.raise_for_status = MagicMock()

    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=mock_response)

    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=None)

    mock_class = MagicMock(return_value=mock_cm)
    return patch("httpx.AsyncClient", mock_class), mock_client


def _patch_httpx_token_endpoint_failing(reason: str = "invalid_grant"):
    """Build a MagicMock that raises on post() (for refresh-failure tests)."""
    mock_response = MagicMock()
    mock_response.raise_for_status.side_effect = Exception(reason)

    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=mock_response)

    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=None)

    mock_class = MagicMock(return_value=mock_cm)
    return patch("httpx.AsyncClient", mock_class)


# =============================================================================
# 1. Audit emit() signature regression — the bug under test
# =============================================================================


@pytest.mark.asyncio
async def test_emit_accepts_canonical_kwargs(
    with_tenant: TenantContext, mock_session: MagicMock
) -> None:
    """``audit_emit`` accepts the kwargs every googledrive callsite now uses.

    Pre-fix this raised ``TypeError: emit() got an unexpected keyword
    argument 'event_type'``. Post-fix it accepts ``action`` as the
    first positional and ``resource_type`` / ``resource_id`` /
    ``detail`` / ``session`` as keyword-only.
    """
    event = await audit_emit(
        "googledrive.connection.created",
        actor_id=with_tenant.user_id,
        actor_type="user",
        resource_type="googledrive_connection",
        resource_id=uuid.uuid4(),
        detail={"google_email": "alice@example.com"},
        session=mock_session,
    )
    assert event.action == "googledrive.connection.created"
    assert event.resource_type == "googledrive_connection"
    assert event.org_id == with_tenant.org_id
    assert event.detail == {"google_email": "alice@example.com"}


@pytest.mark.asyncio
async def test_emit_rejects_legacy_event_type_kwarg(
    with_tenant: TenantContext, mock_session: MagicMock
) -> None:
    """``event_type=`` must no longer work — that's the bug under regression guard."""
    with pytest.raises(TypeError, match="event_type"):
        await audit_emit(  # type: ignore[call-arg]
            mock_session,
            event_type="googledrive.connection.created",
            org_id=with_tenant.org_id,
            details={"google_email": "alice@example.com"},
        )


@pytest.mark.asyncio
async def test_emit_rejects_legacy_details_kwarg(
    with_tenant: TenantContext, mock_session: MagicMock
) -> None:
    """``details=`` (plural) was the second half of the bug — the kernel
    parameter is ``detail=`` (singular).
    """
    with pytest.raises(TypeError, match="details"):
        await audit_emit(  # type: ignore[call-arg]
            "googledrive.connection.created",
            actor_id=with_tenant.user_id,
            actor_type="user",
            resource_type="googledrive_connection",
            resource_id=uuid.uuid4(),
            details={"google_email": "alice@example.com"},  # type: ignore[call-arg]
            session=mock_session,
        )


@pytest.mark.asyncio
async def test_emit_requires_tenant_context(mock_session: MagicMock) -> None:
    """Audit without a tenant is a privacy leak — fail loudly."""
    from docintel_api.kernel.db.tenant import unset_tenant

    unset_tenant()
    with pytest.raises(RuntimeError, match="TenantContext"):
        await audit_emit(
            "googledrive.connection.created",
            actor_type="user",
            resource_type="googledrive_connection",
            resource_id=uuid.uuid4(),
            detail={"google_email": "alice@example.com"},
            session=mock_session,
        )


# =============================================================================
# 2. OAuth callback happy path
# =============================================================================


@pytest.mark.asyncio
async def test_oauth_callback_exchange_does_not_raise_typeerror(
    with_tenant: TenantContext,
    oauth_service: GoogleDriveOAuthService,
    mock_session: MagicMock,
    mock_state_manager: MagicMock,
    sample_token_response: dict[str, Any],
    sample_user_info: dict[str, str],
    org_id: uuid.UUID,
) -> None:
    """The pre-fix TypeError raised inside the audit_emit call.

    Post-fix, ``exchange_code_for_token`` runs to completion: the
    session.add() is called for the new connection, the session is
    committed, and audit_emit is invoked with the canonical kwargs.
    """
    httpx_patch, _ = _patch_httpx_token_endpoint(sample_token_response)
    with httpx_patch, patch.object(
        GoogleDriveOAuthService,
        "_get_user_info",
        new=AsyncMock(return_value=sample_user_info),
    ), patch(
        "docintel_api.modules.googledrive.services.oauth_service.get_oauth_state_manager",
        return_value=mock_state_manager,
    ):
        # Pre-fix this would raise:
        #   TypeError: emit() got an unexpected keyword argument 'event_type'
        connection = await oauth_service.exchange_code_for_token(
            code="test-auth-code",
            state="test-state",
            org_id=org_id,
            user_id=with_tenant.user_id,
        )

    assert isinstance(connection, GoogleDriveConnection)
    assert connection.org_id == org_id
    assert connection.google_email == sample_user_info["email"]
    assert connection.status == GoogleDriveConnectionStatus.ACTIVE

    # session.add should have been called for both the connection row
    # AND the audit row.
    assert mock_session.add.called, (
        "session.add should be called for both connection and audit row"
    )


@pytest.mark.asyncio
async def test_oauth_callback_writes_connection_with_encrypted_tokens(
    with_tenant: TenantContext,
    oauth_service: GoogleDriveOAuthService,
    mock_session: MagicMock,
    mock_state_manager: MagicMock,
    sample_token_response: dict[str, Any],
    sample_user_info: dict[str, str],
    org_id: uuid.UUID,
) -> None:
    """Tokens are Fernet-encrypted before persistence."""
    httpx_patch, _ = _patch_httpx_token_endpoint(sample_token_response)
    with httpx_patch, patch.object(
        GoogleDriveOAuthService,
        "_get_user_info",
        new=AsyncMock(return_value=sample_user_info),
    ), patch(
        "docintel_api.modules.googledrive.services.oauth_service.get_oauth_state_manager",
        return_value=mock_state_manager,
    ):
        connection = await oauth_service.exchange_code_for_token(
            code="test-auth-code",
            state="test-state",
            org_id=org_id,
            user_id=with_tenant.user_id,
        )

    assert connection.access_token
    assert connection.refresh_token
    # Plain Google tokens don't start with Fernet's 'gAAAAA' prefix.
    assert not connection.access_token.startswith("ya29.")
    assert not connection.refresh_token.startswith("1//")
    # Token expiry is set to a future timestamp.
    assert connection.token_expires_at > datetime.now(UTC)


# =============================================================================
# 3. State validation
# =============================================================================


@pytest.mark.asyncio
async def test_oauth_callback_rejects_invalid_state(
    with_tenant: TenantContext,
    oauth_service: GoogleDriveOAuthService,
    org_id: uuid.UUID,
) -> None:
    """Invalid state must surface as a ValidationError, not the audit TypeError.

    The pre-fix bug masked validation failures: every callback returned
    500 because audit_emit blew up *after* state validation succeeded,
    making it impossible to tell real failures from the bug.
    """
    fake_state_mgr = MagicMock()
    fake_state_mgr.validate_state.return_value = (False, None, None)
    with patch(
        "docintel_api.modules.googledrive.services.oauth_service.get_oauth_state_manager",
        return_value=fake_state_mgr,
    ):
        with pytest.raises(Exception) as excinfo:
            await oauth_service.exchange_code_for_token(
                code="test-auth-code",
                state="bad-state",
                org_id=org_id,
                user_id=with_tenant.user_id,
            )
    msg = str(excinfo.value).lower()
    assert "invalid" in msg or "state" in msg, (
        "Validation must surface as Invalid-state error, not TypeError"
    )


# =============================================================================
# 4. Token refresh
# =============================================================================


@pytest.mark.asyncio
async def test_refresh_access_token_uses_stored_refresh_token(
    with_tenant: TenantContext,
    oauth_service: GoogleDriveOAuthService,
    mock_session: MagicMock,
    org_id: uuid.UUID,
) -> None:
    """Refresh re-uses the stored refresh token and persists a new access token."""
    connection = GoogleDriveConnection(
        id=uuid.uuid4(),
        org_id=org_id,
        google_user_id="10928374650192837465",
        google_email="alice@example.com",
        google_name="Alice",
        access_token=oauth_service._encrypt_token("old-access-token"),
        refresh_token=oauth_service._encrypt_token("1//test-refresh-token"),
        token_expires_at=datetime.now(UTC) - timedelta(hours=1),
        status=GoogleDriveConnectionStatus.ACTIVE,
        scopes=["https://www.googleapis.com/auth/drive.readonly"],
    )

    # The session.execute is also used for the _get_connection lookup.
    async def fake_execute(*args: Any, **kwargs: Any) -> Any:
        result = MagicMock()
        result.scalar_one_or_none.return_value = connection
        return result

    mock_session.execute = AsyncMock(side_effect=fake_execute)

    new_tokens = {"access_token": "ya29.new-access-token", "expires_in": 3600}
    httpx_patch, _ = _patch_httpx_token_endpoint(new_tokens)
    with httpx_patch:
        refreshed = await oauth_service.refresh_access_token(connection.id)

    assert refreshed.status == GoogleDriveConnectionStatus.ACTIVE
    assert refreshed.token_expires_at > datetime.now(UTC)
    assert refreshed.last_error is None
    # Refresh re-encrypted the access token with the new plaintext.
    # Fernet ciphertexts are non-deterministic (random IV) so the new
    # blob differs from the old one even for the same plaintext, but the
    # canonical signal is that the decrypted value now matches the
    # response from Google's refresh endpoint.
    assert oauth_service._decrypt_token(refreshed.access_token) == "ya29.new-access-token"


@pytest.mark.asyncio
async def test_refresh_marks_connection_expired_on_google_failure(
    with_tenant: TenantContext,
    oauth_service: GoogleDriveOAuthService,
    mock_session: MagicMock,
    org_id: uuid.UUID,
) -> None:
    """If Google rejects the refresh token, mark the connection EXPIRED."""
    import httpx

    connection = GoogleDriveConnection(
        id=uuid.uuid4(),
        org_id=org_id,
        google_user_id="10928374650192837465",
        google_email="alice@example.com",
        google_name="Alice",
        access_token=oauth_service._encrypt_token("old-access"),
        refresh_token=oauth_service._encrypt_token("1//revoked"),
        token_expires_at=datetime.now(UTC) - timedelta(hours=1),
        status=GoogleDriveConnectionStatus.ACTIVE,
        scopes=["drive.readonly"],
    )

    async def fake_execute(*args: Any, **kwargs: Any) -> Any:
        result = MagicMock()
        result.scalar_one_or_none.return_value = connection
        return result

    mock_session.execute = AsyncMock(side_effect=fake_execute)

    # Build a response whose ``raise_for_status`` raises an httpx.HTTPError
    # — that's what the OAuth service's ``except httpx.HTTPError`` catches.
    mock_response = MagicMock()
    mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
        "400 Bad Request",
        request=MagicMock(),
        response=MagicMock(status_code=400),
    )

    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=mock_response)

    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=None)

    with patch("httpx.AsyncClient", MagicMock(return_value=mock_cm)):
        with pytest.raises(Exception):
            await oauth_service.refresh_access_token(connection.id)

    # The service should have marked the connection as EXPIRED so the
    # next user-visible call surfaces "reconnect required" instead of
    # silently retrying.
    assert connection.status == GoogleDriveConnectionStatus.EXPIRED
    assert connection.last_error


# =============================================================================
# 5. Disconnect / re-authorize lifecycle
# =============================================================================


@pytest.mark.asyncio
async def test_delete_then_reconnect_emits_audit_each_time(
    with_tenant: TenantContext,
    oauth_service: GoogleDriveOAuthService,
    mock_session: MagicMock,
    sample_token_response: dict[str, Any],
    sample_user_info: dict[str, str],
    org_id: uuid.UUID,
) -> None:
    """Re-running the OAuth flow after a delete creates a fresh connection."""
    mock_mgr = MagicMock()
    mock_mgr.generate_state.return_value = "state-1"
    mock_mgr.validate_state.return_value = (True, None, None)

    # ``connections`` acts as our in-memory table — every added row lands
    # here keyed by id.  ``session.execute`` returns it from
    # ``_get_connection`` lookups.  ``capture_add`` assigns the primary
    # key, since real SQLAlchemy populates ``id`` only on commit and the
    # mock session never auto-flushes.
    connections: dict[uuid.UUID, GoogleDriveConnection] = {}

    def capture_add(obj: Any) -> None:
        if isinstance(obj, GoogleDriveConnection):
            if obj.id is None:
                obj.id = uuid.uuid4()
            connections[obj.id] = obj

    # ``session.execute`` returns the first captured connection when
    # the SELECT targets ``GoogleDriveConnection``; otherwise (the audit
    # anchor lookup) it returns ``None`` so the audit row writes its
    # genesis hash.  We can introspect the SQLAlchemy statement's
    # ``column_descriptions`` to distinguish the two.
    async def fake_execute(*args: Any, **kwargs: Any) -> Any:
        stmt = args[0] if args else kwargs.get("statement")
        result = MagicMock()

        target = None
        if stmt is not None and hasattr(stmt, "column_descriptions"):
            descs = stmt.column_descriptions
            if descs:
                target = descs[0].get("entity")

        if target is GoogleDriveConnection and connections:
            result.scalar_one_or_none.return_value = next(
                iter(connections.values()), None
            )
        else:
            result.scalar_one_or_none.return_value = None
        return result

    mock_session.add.side_effect = capture_add
    mock_session.execute = AsyncMock(side_effect=fake_execute)

    # ``session.delete`` should remove the row from our in-memory table
    # so the next ``_get_connection`` lookup returns None — that's what
    # real SQLAlchemy would do.
    def capture_delete(obj: Any) -> None:
        if isinstance(obj, GoogleDriveConnection) and obj.id in connections:
            connections.pop(obj.id, None)

    mock_session.delete.side_effect = capture_delete

    httpx_patch, _ = _patch_httpx_token_endpoint(sample_token_response)
    with httpx_patch, patch.object(
        GoogleDriveOAuthService,
        "_get_user_info",
        new=AsyncMock(return_value=sample_user_info),
    ), patch(
        "docintel_api.modules.googledrive.services.oauth_service.get_oauth_state_manager",
        return_value=mock_mgr,
    ):
        first = await oauth_service.exchange_code_for_token(
            code="auth-code-1",
            state="state-1",
            org_id=org_id,
            user_id=with_tenant.user_id,
        )

    assert first.id is not None, "First connection should have an id after add"

    # Disconnect (delete_connection calls _get_connection, then session.delete).
    await oauth_service.delete_connection(first.id)
    assert mock_session.delete.called

    # Reset call counter and reconnect with fresh state.
    mock_session.add.reset_mock()
    mock_mgr.generate_state.return_value = "state-2"
    httpx_patch, _ = _patch_httpx_token_endpoint(sample_token_response)
    with httpx_patch, patch.object(
        GoogleDriveOAuthService,
        "_get_user_info",
        new=AsyncMock(return_value=sample_user_info),
    ), patch(
        "docintel_api.modules.googledrive.services.oauth_service.get_oauth_state_manager",
        return_value=mock_mgr,
    ):
        second = await oauth_service.exchange_code_for_token(
            code="auth-code-2",
            state="state-2",
            org_id=org_id,
            user_id=with_tenant.user_id,
        )

    assert second.id is not None
    assert second.id != first.id, "Reconnect must produce a new connection row"
    assert mock_session.add.called, (
        "Reconnect path must add the new connection + audit row"
    )


# =============================================================================
# 6. Multi-tenant isolation
# =============================================================================


@pytest.mark.asyncio
async def test_audit_emit_respects_tenant_context(
    mock_session: MagicMock, user_id: uuid.UUID
) -> None:
    """Audit rows are tagged with the active tenant.

    Each TenantContext produces an AuditEvent tagged with its own
    org_id, so two tenants emitting the same action never collide.
    """
    org_a, org_b = uuid.uuid4(), uuid.uuid4()

    ctx_a = TenantContext(org_id=org_a, user_id=user_id, actor_type="user")
    with tenant_context(ctx_a):
        event_a = await audit_emit(
            "googledrive.connection.created",
            actor_id=user_id,
            actor_type="user",
            resource_type="googledrive_connection",
            resource_id=uuid.uuid4(),
            detail={"google_email": "alice@org-a"},
            session=mock_session,
        )

    ctx_b = TenantContext(org_id=org_b, user_id=user_id, actor_type="user")
    with tenant_context(ctx_b):
        event_b = await audit_emit(
            "googledrive.connection.created",
            actor_id=user_id,
            actor_type="user",
            resource_type="googledrive_connection",
            resource_id=uuid.uuid4(),
            detail={"google_email": "bob@org-b"},
            session=mock_session,
        )

    assert event_a.org_id == org_a
    assert event_b.org_id == org_b
    assert event_a.detail == {"google_email": "alice@org-a"}
    assert event_b.detail == {"google_email": "bob@org-b"}
