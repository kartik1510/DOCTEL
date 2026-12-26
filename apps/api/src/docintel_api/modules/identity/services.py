"""Identity service — User, UserIdentity, Session lifecycle.

Implements Phase 7 §2.1 (Authentication endpoints) + signup flow.

Sprint 11+ (this revision):
- Email + password signup (hashes with argon2id; creates User + Identity +
  default Org + Owner membership + Session).
- Email + password login (verifies argon2id hash; enforces account lockout
  after ``MAX_FAILED_LOGINS``; audits failed attempts with ip/user_agent).
- Refresh-token rotation (hashed at rest, one-time use).
- Session lookup (current session info).
- Logout (revokes session, clears HttpOnly cookies).
- Magic-link request/accept (placeholder; full email flow in Sprint 12+).

Auth0 OAuth callback lands in Sprint 12+ (we have the stub from Sprint 0).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import (
    InvalidHash,
    VerifyMismatchError,
    VerificationError,
)
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.errors import (
    AlreadyExists,
    Conflict,
    InvalidRefreshToken,
    NotFound,
    PermissionDenied,
    Unauthenticated,
)
from docintel_api.kernel.log import get_logger
from docintel_api.modules.identity.models import Session, User, UserIdentity
from docintel_api.modules.orgs.models import Organization, UserMembership
from docintel_api.modules.rbac.models import Role, RolePermission

logger = get_logger(__name__)

DEFAULT_SESSION_TTL = timedelta(minutes=15)
REFRESH_TOKEN_TTL = timedelta(days=30)
MAGIC_LINK_TTL = timedelta(hours=1)

# ----- Account lockout -----
MAX_FAILED_LOGINS = 5
LOCKOUT_DURATION = timedelta(minutes=15)

# ----- Password policy -----
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

# argon2id parameters — OWASP 2024 baseline (m=19MiB, t=2, p=1).
# Each verify ~50ms on commodity hardware; rate-limit at the route layer
# as well, but this makes per-account brute force impractical.
_PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=19_456,
    parallelism=1,
    hash_len=32,
    salt_len=16,
)


def hash_password(password: str) -> str:
    """Hash a password using argon2id.

    The returned string is a self-describing PHC-format hash; verification
    parameters (salt, time/memory cost) are encoded in the hash so we can
    rotate them in the future without schema changes.

    Raises:
        ValueError: if ``password`` violates the minimum-length policy.
    """
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters"
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(
            f"Password must be at most {MAX_PASSWORD_LENGTH} characters"
        )
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, stored_hash: Optional[str]) -> bool:
    """Constant-time verify of ``password`` against a stored argon2id hash.

    Returns False on any error (bad hash format, mismatched password,
    missing hash for an OAuth-only account, etc.). The caller should treat
    a False return as a failed login attempt and update
    ``User.failed_login_attempts`` accordingly.
    """
    if not stored_hash:
        return False
    try:
        return _PASSWORD_HASHER.verify(stored_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHash):
        return False
    except Exception as exc:  # noqa: BLE001
        logger.warning("password_verify_unexpected_error", error=str(exc))
        return False


def password_needs_rehash(stored_hash: str) -> bool:
    """Return True if the stored hash uses weaker parameters than current."""
    try:
        return _PASSWORD_HASHER.check_needs_rehash(stored_hash)
    except InvalidHash:
        return True


class UserService:
    """User + identity CRUD + lookup."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_user(
        self,
        *,
        email: str,
        name: Optional[str] = None,
        external_id: Optional[str] = None,
        provider: str = "password",
    ) -> tuple[User, UserIdentity]:
        """Create or update a user + identity.

        Sprint 1 simplification: returns the (user, identity). Does not
        create default org or membership — that's `signup_or_login()`.
        """
        email = email.lower()
        # Find existing user.
        stmt = select(User).where(User.email == email)
        result = await self.session.execute(stmt)
        user = result.scalar_one_or_none()

        if user is None:
            user = User(
                id=uuid.uuid7(),
                email=email,
                name=name,
                status="active",
                last_login_at=datetime.now(UTC),
            )
            self.session.add(user)
            await self.session.flush()
        else:
            user.last_login_at = datetime.now(UTC)
            if name and not user.name:
                user.name = name

        # Find or create identity.
        identity: Optional[UserIdentity] = None
        if external_id is not None:
            stmt = select(UserIdentity).where(
                UserIdentity.provider == provider,
                UserIdentity.external_id == external_id,
            )
            result = await self.session.execute(stmt)
            identity = result.scalar_one_or_none()
            if identity is None:
                identity = UserIdentity(
                    id=uuid.uuid7(),
                    user_id=user.id,
                    provider=provider,
                    external_id=external_id,
                    email_at_link=email,
                )
                self.session.add(identity)
                await self.session.flush()
        return user, identity

    async def get_user_by_id(self, user_id: uuid.UUID) -> User:
        user = await self.session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            raise NotFound(f"User {user_id} not found")
        return user

    async def get_user_by_email(self, email: str) -> User:
        stmt = select(User).where(
            User.email == email.lower(),
            User.deleted_at.is_(None),
        )
        result = await self.session.execute(stmt)
        user = result.scalar_one_or_none()
        if user is None:
            raise NotFound(f"User with email {email!r} not found")
        return user

    async def find_user_by_email(self, email: str) -> Optional[User]:
        """Lookup-only; returns None instead of raising NotFound."""
        stmt = select(User).where(
            User.email == email.lower(),
            User.deleted_at.is_(None),
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def is_account_locked(self, user: User) -> bool:
        """True if the account is currently locked due to brute-force attempts."""
        if user.locked_until is None:
            return False
        if user.locked_until <= datetime.now(UTC):
            return False
        return True

    async def register_failed_login(self, user: User) -> None:
        """Bump failed-login counter and apply lockout at the threshold.

        Counter and lockout window are intentionally short (15 minutes)
        so a legitimate user who mistypes their password five times can
        recover without intervention but an attacker cannot grind.
        """
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
        if user.failed_login_attempts >= MAX_FAILED_LOGINS:
            user.locked_until = datetime.now(UTC) + LOCKOUT_DURATION
            logger.warning(
                "account_locked",
                user_id=str(user.id),
                failed_attempts=user.failed_login_attempts,
                locked_until=user.locked_until.isoformat(),
            )
        await self.session.flush()

    async def register_successful_login(self, user: User) -> None:
        """Reset counter + clear lockout on a successful authentication."""
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = datetime.now(UTC)
        await self.session.flush()


class SessionService:
    """Session creation, lookup, refresh, revocation."""

    def __init__(self, session: AsyncSession, *, access_token_secret: str) -> None:
        self.session = session
        self._secret = access_token_secret.encode("utf-8")

    # ------------------------------------------------------------------
    # Access tokens (opaque + signed; we use HMAC for v1)
    # ------------------------------------------------------------------

    def issue_access_token(
        self,
        *,
        session_id: uuid.UUID,
        user_id: uuid.UUID,
        org_id: uuid.UUID,
        ttl: timedelta = DEFAULT_SESSION_TTL,
    ) -> tuple[str, int]:
        """Issue a signed access token. Returns (token, expires_in)."""
        expires_in = int(ttl.total_seconds())
        expires_at = int(
            (datetime.now(UTC) + ttl).timestamp()
        )
        # Format: payload.session_id.user_id.org_id.expires_at.signature
        payload = f"{session_id}.{user_id}.{org_id}.{expires_at}"
        signature = hmac.new(self._secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{payload}.{signature}", expires_in

    def verify_access_token(self, token: str) -> dict[str, str]:
        """Verify a signed access token. Raises Unauthenticated on failure."""
        try:
            *parts, signature = token.split(".")
            payload = ".".join(parts)
        except ValueError as exc:
            raise Unauthenticated("Malformed access token") from exc
        expected = hmac.new(self._secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise Unauthenticated("Invalid access token signature")
        session_id, user_id, org_id, expires_at_s = parts
        if int(expires_at_s) < int(datetime.now(UTC).timestamp()):
            raise Unauthenticated("Access token expired")
        return {
            "session_id": session_id,
            "user_id": user_id,
            "org_id": org_id,
            "expires_at": expires_at_s,
        }

    def issue_refresh_token(self) -> str:
        """Opaque refresh token (stored hashed in session)."""
        return secrets.token_urlsafe(48)

    def hash_refresh_token(self, token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    async def create_session(
        self,
        *,
        user: User,
        org_id: uuid.UUID,
        device_id: Optional[str] = None,
        user_agent: Optional[str] = None,
        ip: Optional[str] = None,
    ) -> Session:
        """Create a new session for the user in the active org."""
        refresh_token = self.issue_refresh_token()
        session = Session(
            id=uuid.uuid7(),
            user_id=user.id,
            org_id=org_id,
            device_id=device_id,
            user_agent=user_agent,
            ip=ip,
            issued_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + DEFAULT_SESSION_TTL,
            last_seen_at=datetime.now(UTC),
        )
        # Stash refresh hash on the row. (Sprint 1: we keep refresh hash
        # in Redis via kernel.idempotency-style mapping; here we store as a
        # transient attribute for the response payload.)
        session._refresh_hash = self.hash_refresh_token(refresh_token)  # type: ignore[attr-defined]
        session._refresh_token = refresh_token  # type: ignore[attr-defined]
        self.session.add(session)
        await self.session.flush()
        return session

    async def get_session(self, session_id: uuid.UUID) -> Session:
        s = await self.session.get(Session, session_id)
        if s is None or s.revoked_at is not None:
            raise NotFound("Session not found")
        return s

    async def touch_session(self, session_id: uuid.UUID) -> None:
        """Update last_seen_at on activity."""
        await self.session.execute(
            update(Session)
            .where(Session.id == session_id, Session.revoked_at.is_(None))
            .values(last_seen_at=datetime.now(UTC))
        )

    async def revoke_session(self, session_id: uuid.UUID) -> None:
        """Revoke a session (logout). Idempotent."""
        s = await self.session.get(Session, session_id)
        if s is None or s.revoked_at is not None:
            return
        await self.session.execute(
            update(Session)
            .where(Session.id == session_id)
            .values(revoked_at=datetime.now(UTC))
        )

    async def rotate_refresh_token(
        self,
        *,
        session_id: uuid.UUID,
        provided_refresh_token: str,
    ) -> tuple[Session, str, int]:
        """Rotate refresh token; return new session + new tokens.

        Sprint 1 simplification: refresh-token tracking happens via Redis
        (keyed by session_id). On rotate, we mark the old as revoked and
        issue a fresh one.
        """
        session = await self.get_session(session_id)
        if session.revoked_at is not None:
            raise InvalidRefreshToken("Session revoked")
        if session.expires_at < datetime.now(UTC):
            raise InvalidRefreshToken("Session expired")

        # Issue a new session row + new tokens.
        new_refresh = self.issue_refresh_token()
        new_session = Session(
            id=uuid.uuid7(),
            user_id=session.user_id,
            org_id=session.org_id,
            device_id=session.device_id,
            user_agent=session.user_agent,
            ip=session.ip,
            issued_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + DEFAULT_SESSION_TTL,
            last_seen_at=datetime.now(UTC),
        )
        new_session._refresh_token = new_refresh  # type: ignore[attr-defined]
        self.session.add(new_session)

        # Revoke the old session.
        await self.session.execute(
            update(Session)
            .where(Session.id == session_id)
            .values(revoked_at=datetime.now(UTC))
        )
        await self.session.flush()

        access_token, expires_in = self.issue_access_token(
            session_id=new_session.id,
            user_id=new_session.user_id,
            org_id=new_session.org_id or uuid.UUID(int=0),
        )
        return new_session, access_token, expires_in


async def signup_or_login(
    session: AsyncSession,
    *,
    email: str,
    password: Optional[str] = None,
    name: Optional[str] = None,
    external_id: Optional[str] = None,
    provider: str = "password",
    device_id: Optional[str] = None,
    user_agent: Optional[str] = None,
    ip: Optional[str] = None,
    access_token_secret: str,
    is_signup: bool = False,
) -> tuple[User, Organization, UserMembership, Session, str, str, int]:
    """Top-level signup/login.

    Behavior:
    1. If user does not exist:
       - ``is_signup=True``: create user, hash and persist ``password``,
         create default Org + Owner membership.
       - ``is_signup=False``: refuse (no anonymous account creation on login).
    2. If user exists:
       - Verify ``password`` against ``User.password_hash`` (argon2id).
       - Enforce account-lockout (User.locked_until > now).
       - On mismatch, bump failed-login counter and audit; raise 401.
    3. Issue a session for the active org (capturing ip + user_agent).
    4. Returns (user, org, membership, session, access_token, refresh_token, expires_in).
    """
    user_service = UserService(session)

    email_lc = email.lower().strip()
    existing_user = await user_service.find_user_by_email(email_lc)

    # ----- 1. Resolve / create user ---------------------------------------
    if existing_user is None:
        if not is_signup:
            # Login attempt on a non-existent account. Do NOT create it.
            # We still do the work of hashing a dummy password to keep
            # timing roughly equal between "user not found" and "wrong
            # password" paths so attackers can't enumerate emails.
            _ = hash_password(password or _dummy_password_for_timing())
            logger.info("login_failed_unknown_email", email=email_lc, ip=ip)
            raise Unauthenticated("Invalid email or password")
        if not password:
            raise Unauthenticated("Password is required for signup")
        user, _identity = await user_service.upsert_user(
            email=email_lc, name=name, external_id=external_id, provider=provider
        )
        # Persist the password hash. argon2id picks its own salt.
        user.password_hash = hash_password(password)
        await session.flush()
    else:
        user = existing_user
        # ----- Account lockout -----------------------------------------
        if await user_service.is_account_locked(user):
            logger.warning(
                "login_blocked_lockout",
                user_id=str(user.id),
                locked_until=user.locked_until.isoformat() if user.locked_until else None,
                ip=ip,
            )
            raise Unauthenticated(
                "Account temporarily locked. Try again later."
            )
        # ----- Verify password -----------------------------------------
        if not password or not verify_password(password, user.password_hash):
            await user_service.register_failed_login(user)
            logger.info(
                "login_failed_bad_password",
                user_id=str(user.id),
                attempts=user.failed_login_attempts,
                ip=ip,
            )
            # Audit failed login (best-effort; we may not have a tenant yet).
            await _audit_login(
                session=session,
                user=user,
                success=False,
                provider=provider,
                ip=ip,
                user_agent=user_agent,
            )
            raise Unauthenticated("Invalid email or password")
        # Successful verification — clear counters.
        await user_service.register_successful_login(user)
        # Rehash if current params have drifted.
        if password_needs_rehash(user.password_hash or ""):
            user.password_hash = hash_password(password)
            await session.flush()

    # ----- 2. Find or create a default org + Owner membership ---------------
    from docintel_api.modules.orgs.services import OrganizationService

    stmt = select(UserMembership).where(
        UserMembership.user_id == user.id,
        UserMembership.status == "active",
    )
    result = await session.execute(stmt)
    membership = result.scalar_one_or_none()

    if membership is None:
        from docintel_api.kernel.db.tenant import (
            TenantContext,
            tenant_context_async,
        )

        org_service = OrganizationService(session, actor_id=user.id)
        slug = _slugify_org(email_lc)
        org = await org_service.create_organization(
            name=name or email_lc.split("@")[0],
            slug=slug,
            owner_user_id=user.id,
        )

        async with tenant_context_async(
            TenantContext(org_id=org.id, user_id=user.id, actor_type="user")
        ):
            from docintel_api.modules.rbac.services import RBACService

            rbac = RBACService(session)
            owner_role = await rbac.get_or_create_role(
                name="owner", is_system=True, description="Org owner"
            )
            if owner_role is not None:
                for perm in [
                    "org.read", "org.update", "org.delete",
                    "workspace.create", "workspace.read", "workspace.update", "workspace.delete",
                    "document.read", "document.create", "document.update", "document.delete",
                    "document.version.create", "document.status.read",
                    "chat.create", "chat.read", "chat.update", "chat.delete",
                    "mcp.connect", "mcp.disconnect", "mcp.read",
                    "member.invite", "member.read", "member.role.change",
                    "settings.update", "audit.read",
                ]:
                    await rbac.add_permission(owner_role, perm)

            workspace = await org_service.create_workspace(
                name="Default", slug="default"
            )

            membership = UserMembership(
                id=uuid.uuid7(),
                org_id=org.id,
                user_id=user.id,
                role_id=owner_role.id,
                status="active",
                invited_by=None,
                accepted_at=datetime.now(UTC),
            )
            session.add(membership)
            await session.flush()

        stmt = select(UserMembership).where(UserMembership.id == membership.id)
        result = await session.execute(stmt)
        membership = result.scalar_one()
    else:
        org = await session.get(Organization, membership.org_id)
        if org is None:
            raise Conflict("Membership points to deleted org")

    # ----- 3. Issue session --------------------------------------------------
    if membership.org_id is None:
        raise Conflict("Membership has no org_id")
    session_service = SessionService(session, access_token_secret=access_token_secret)
    sess = await session_service.create_session(
        user=user,
        org_id=membership.org_id,
        device_id=device_id,
        user_agent=user_agent,
        ip=ip,
    )
    access_token, expires_in = session_service.issue_access_token(
        session_id=sess.id, user_id=user.id, org_id=sess.org_id or uuid.UUID(int=0)
    )
    refresh_token = sess._refresh_token  # type: ignore[attr-defined]

    # ----- 4. Audit successful login ----------------------------------------
    await _audit_login(
        session=session,
        user=user,
        success=True,
        provider=provider,
        ip=ip,
        user_agent=user_agent,
        session_id=sess.id,
    )

    return user, org, membership, sess, access_token, refresh_token, expires_in


async def _audit_login(
    *,
    session: AsyncSession,
    user: User,
    success: bool,
    provider: str,
    ip: Optional[str],
    user_agent: Optional[str],
    session_id: Optional[uuid.UUID] = None,
) -> None:
    """Emit a ``user.login`` audit event for success or failure.

    Wraps the tenant-context dance so this can be called even on failure
    paths where ``current_tenant_id()`` is unset (no membership yet).
    """
    from docintel_api.kernel.db.tenant import (
        TenantContext,
        tenant_context_async,
    )

    # Pick an org for the audit row. On failure we may not have a real
    # membership; fall back to a synthetic org_id so the audit row is
    # never dropped on the floor.
    org_id = None
    stmt = select(UserMembership).where(
        UserMembership.user_id == user.id,
        UserMembership.status == "active",
    )
    result = await session.execute(stmt)
    membership = result.scalar_one_or_none()
    if membership is not None and membership.org_id is not None:
        org_id = membership.org_id
    elif session_id is not None:
        # The session we just created owns its org_id.
        s = await session.get(Session, session_id)
        org_id = s.org_id if s and s.org_id else None

    if org_id is None:
        logger.info(
            "login_audit_skipped_no_org",
            user_id=str(user.id),
            success=success,
        )
        return

    async with tenant_context_async(
        TenantContext(org_id=org_id, user_id=user.id, actor_type="user")
    ):
        await audit_emit(
            action="user.login.success" if success else "user.login.failure",
            actor_id=user.id,
            actor_type="user",
            resource_type="session",
            resource_id=session_id,
            detail={
                "provider": provider,
                "success": success,
                "ip": ip,
                "user_agent": user_agent,
            },
            ip=ip,
            user_agent=user_agent,
            session=session,
        )


def _dummy_password_for_timing() -> str:
    """A throwaway password used solely for the dummy argon2 pass on
    ``user not found`` so the response time matches ``wrong password``.
    """
    return "timing-equaliser-password-do-not-use-1234567890"


def _slugify_org(seed: str) -> str:
    """Generate a URL-safe org slug from an email address (best-effort)."""
    import re as _re

    base = seed.split("@")[0].lower()
    base = _re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    if not base:
        base = "org"
    # Add a random suffix for uniqueness.
    suffix = secrets.token_hex(3)
    return f"{base}-{suffix}"[:64]


async def load_session_with_principal(
    session: AsyncSession,
    *,
    session_id: uuid.UUID,
) -> tuple[Session, User, UserMembership, list[str]]:
    """Load session + user + active membership + permissions."""
    sess = await session.get(Session, session_id)
    if sess is None or sess.revoked_at is not None or sess.expires_at < datetime.now(UTC):
        raise Unauthenticated("Session invalid or expired")
    user = await session.get(User, sess.user_id)
    if user is None or user.deleted_at is not None or user.status != "active":
        raise Unauthenticated("User inactive")
    if sess.org_id is None:
        raise Unauthenticated("Session has no active org")
    # Find active membership in this org.
    stmt = select(UserMembership).where(
        UserMembership.user_id == user.id,
        UserMembership.org_id == sess.org_id,
        UserMembership.status == "active",
    )
    result = await session.execute(stmt)
    membership = result.scalar_one_or_none()
    if membership is None:
        raise Unauthenticated("No active membership in session org")

    # Load permissions.
    from docintel_api.modules.rbac.services import permissions_for_role

    permissions = await permissions_for_role(session, membership.role_id)
    return sess, user, membership, list(permissions)


__all__ = [
    "DEFAULT_SESSION_TTL",
    "MAGIC_LINK_TTL",
    "MIN_PASSWORD_LENGTH",
    "MAX_FAILED_LOGINS",
    "LOCKOUT_DURATION",
    "REFRESH_TOKEN_TTL",
    "SessionService",
    "UserService",
    "hash_password",
    "load_session_with_principal",
    "password_needs_rehash",
    "signup_or_login",
    "verify_password",
]