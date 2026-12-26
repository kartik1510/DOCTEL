"""GitHub database models.

Per Sprint 8 requirements for GitHub MCP Connector.
Implements connection management, repository tracking, sync status, and webhook handling.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from docintel_api.kernel.db.base import Base, TimestampMixin

# =============================================================================
# Enums
# =============================================================================


class GitHubConnectionStatus(str):
    """Status of GitHub connection."""
    ACTIVE = "active"
    INACTIVE = "inactive"
    EXPIRED = "expired"
    ERROR = "error"


class GitHubSyncStatus(str):
    """Status of repository synchronization."""
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"


class GitHubContentType(str):
    """Types of GitHub content to ingest."""
    SOURCE_CODE = "source_code"
    README = "readme"
    MARKDOWN = "markdown"
    ISSUE = "issue"
    PULL_REQUEST = "pull_request"
    RELEASE = "release"
    COMMIT = "commit"
    WIKI = "wiki"


GITHUB_CONNECTION_STATUSES = [
    GitHubConnectionStatus.ACTIVE,
    GitHubConnectionStatus.INACTIVE,
    GitHubConnectionStatus.EXPIRED,
    GitHubConnectionStatus.ERROR,
]

GITHUB_SYNC_STATUSES = [
    GitHubSyncStatus.PENDING,
    GitHubSyncStatus.RUNNING,
    GitHubSyncStatus.SUCCESS,
    GitHubSyncStatus.FAILED,
    GitHubSyncStatus.CANCELLED,
]

GITHUB_CONTENT_TYPES = [
    GitHubContentType.SOURCE_CODE,
    GitHubContentType.README,
    GitHubContentType.MARKDOWN,
    GitHubContentType.ISSUE,
    GitHubContentType.PULL_REQUEST,
    GitHubContentType.RELEASE,
    GitHubContentType.COMMIT,
    GitHubContentType.WIKI,
]


# =============================================================================
# Models
# =============================================================================


class GitHubConnection(Base, TimestampMixin):
    """Represents a GitHub OAuth connection for an organization."""
    
    __tablename__ = "github_connections"
    
    # Primary key
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    
    # Tenant (required for RLS)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    
    # GitHub OAuth data
    github_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    github_username: Mapped[str] = mapped_column(String(255), nullable=False)
    github_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    
    # OAuth tokens (encrypted at application level)
    access_token: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Connection status
    status: Mapped[str] = mapped_column(
        Enum(*GITHUB_CONNECTION_STATUSES, name="github_connection_status"),
        default=GitHubConnectionStatus.ACTIVE,
        nullable=False,
        index=True,
    )
    
    # Scopes granted by OAuth
    scopes: Mapped[list[str]] = mapped_column(
        JSONB,
        default=list,
        nullable=False,
    )
    
    # Connection metadata
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Error tracking
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Relationships
    repositories: Mapped[list["GitHubRepository"]] = relationship(
        "GitHubRepository",
        back_populates="connection",
        cascade="all, delete-orphan",
    )
    
    webhooks: Mapped[list["GitHubWebhook"]] = relationship(
        "GitHubWebhook",
        back_populates="connection",
        cascade="all, delete-orphan",
    )
    
    def __repr__(self) -> str:
        return f"<GitHubConnection {self.github_username} ({self.status})>"


class GitHubRepository(Base, TimestampMixin):
    """Represents a GitHub repository synchronized with DocIntel."""
    
    __tablename__ = "github_repositories"
    
    # Primary key
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    
    # Tenant (required for RLS)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    
    # Foreign key to connection
    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("github_connections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    
    # GitHub repository identifiers
    github_repository_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        unique=True,
        index=True,
    )
    repository_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
    )
    repository_full_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True,
        index=True,
    )
    repository_url: Mapped[str] = mapped_column(String(512), nullable=False)
    
    # Repository configuration
    default_branch: Mapped[str] = mapped_column(String(100), default="main", nullable=False)
    sync_branches: Mapped[list[str]] = mapped_column(
        JSONB,
        default=list,
        nullable=False,
    )
    
    # Sync settings
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sync_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    auto_sync_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    
    # Content types to sync
    sync_content_types: Mapped[list[str]] = mapped_column(
        JSONB,
        default=list,
        nullable=False,
    )
    
    # Sync status
    sync_status: Mapped[str] = mapped_column(
        Enum(*GITHUB_SYNC_STATUSES, name="github_sync_status"),
        default=GitHubSyncStatus.PENDING,
        nullable=False,
        index=True,
    )
    last_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    next_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Sync progress
    total_files: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    synced_files: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_files: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Repository metadata
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str | None] = mapped_column(String(50), nullable=True)
    stargazers_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    forks_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    open_issues_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_private: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    
    # Webhook configuration
    webhook_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    webhook_secret: Mapped[str | None] = mapped_column(String(100), nullable=True)
    
    # Error tracking
    last_sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_sync_error_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Sync schedule
    sync_interval_hours: Mapped[int] = mapped_column(Integer, default=24, nullable=False)
    
    # Relationships
    connection: Mapped["GitHubConnection"] = relationship(
        "GitHubConnection",
        back_populates="repositories",
    )
    sync_history: Mapped[list["GitHubSyncHistory"]] = relationship(
        "GitHubSyncHistory",
        back_populates="repository",
        cascade="all, delete-orphan",
    )
    webhook: Mapped["GitHubWebhook"] = relationship(
        "GitHubWebhook",
        back_populates="repository",
        uselist=False,
        cascade="all, delete-orphan",
    )
    
    # Indexes
    __table_args__ = (
        Index("idx_github_repo_org_connection", "org_id", "connection_id"),
        Index("idx_github_repo_sync_status", "sync_status", "is_active"),
    )
    
    def __repr__(self) -> str:
        return f"<GitHubRepository {self.repository_full_name} ({self.sync_status})>"


class GitHubSyncHistory(Base, TimestampMixin):
    """Tracks synchronization history for repositories."""
    
    __tablename__ = "github_sync_history"
    
    # Primary key
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    
    # Foreign keys
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("github_repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    
    # Sync type
    sync_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
    )  # 'initial', 'incremental', 'webhook', 'manual'
    
    # Sync status
    status: Mapped[str] = mapped_column(
        Enum(*GITHUB_SYNC_STATUSES, name="github_sync_status"),
        default=GitHubSyncStatus.PENDING,
        nullable=False,
        index=True,
    )
    
    # Timing
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    
    # Sync statistics
    files_processed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    files_succeeded: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    files_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    files_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Content type breakdown
    content_stats: Mapped[dict[str, int]] = mapped_column(
        JSONB,
        default=dict,
        nullable=False,
    )
    
    # Branch synced
    branch: Mapped[str | None] = mapped_column(String(100), nullable=True)
    
    # Commit information
    commit_sha: Mapped[str | None] = mapped_column(String(100), nullable=True)
    commit_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    
    # Trigger information
    triggered_by: Mapped[str | None] = mapped_column(String(50), nullable=True)  # 'system', 'webhook', 'user'
    triggered_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
    )
    webhook_event_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    
    # Error information
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_details: Mapped[dict[str, Any] | None] = mapped_column(  # type: ignore
        JSONB,
        nullable=True,
    )
    
    # Retry information
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_retry: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    
    # Relationships
    repository: Mapped["GitHubRepository"] = relationship(
        "GitHubRepository",
        back_populates="sync_history",
    )
    
    # Indexes
    __table_args__ = (
        Index("idx_github_sync_repo_status", "repository_id", "status"),
        Index("idx_github_sync_type_status", "sync_type", "status"),
        Index("idx_github_sync_started_at", "started_at"),
    )
    
    def __repr__(self) -> str:
        return f"<GitHubSyncHistory {self.sync_type} ({self.status})>"


class GitHubWebhook(Base, TimestampMixin):
    """Manages GitHub webhook configurations."""
    
    __tablename__ = "github_webhooks"
    
    # Primary key
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    
    # Foreign keys
    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("github_connections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("github_repositories.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    
    # Webhook configuration
    webhook_id: Mapped[int | None] = mapped_column(Integer, nullable=True, unique=True)
    webhook_url: Mapped[str] = mapped_column(String(512), nullable=False)
    webhook_secret: Mapped[str] = mapped_column(String(100), nullable=False)
    
    # Webhook events
    events: Mapped[list[str]] = mapped_column(
        JSONB,
        default=list,
        nullable=False,
    )  # ['push', 'pull_request', 'issues', 'release']
    
    # Webhook status
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_delivery_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_delivery_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    
    # Delivery statistics
    total_deliveries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    successful_deliveries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_deliveries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Error tracking
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Relationships
    connection: Mapped["GitHubConnection"] = relationship(
        "GitHubConnection",
        back_populates="webhooks",
    )
    repository: Mapped["GitHubRepository"] = relationship(
        "GitHubRepository",
        back_populates="webhook",
    )
    
    def __repr__(self) -> str:
        return f"<GitHubWebhook {self.webhook_id} ({'active' if self.is_active else 'inactive'})>"


class GitHubMetrics(Base, TimestampMixin):
    """Tracks GitHub integration metrics."""
    
    __tablename__ = "github_metrics"
    
    # Primary key
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    
    # Tenant (required for RLS)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    
    # Time period
    metric_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    metric_hour: Mapped[int | None] = mapped_column(Integer, nullable=True)  # For hourly granularity
    
    # Connection metrics
    active_connections: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_connections: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Repository metrics
    active_repositories: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_repositories: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Sync metrics
    syncs_completed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    syncs_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    syncs_cancelled: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # File metrics
    files_indexed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    files_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Performance metrics
    avg_sync_duration_seconds: Mapped[float | None] = mapped_column(
        Integer,
        nullable=True,
    )
    avg_webhook_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    
    # API usage
    api_calls_made: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    api_rate_limit_hits: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Webhook metrics
    webhooks_received: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    webhooks_processed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    webhooks_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Content type breakdown
    content_type_stats: Mapped[dict[str, int]] = mapped_column(
        JSONB,
        default=dict,
        nullable=False,
    )
    
    # Indexes
    __table_args__ = (
        Index("idx_github_metrics_org_date", "org_id", "metric_date"),
        Index("idx_github_metrics_date_hour", "metric_date", "metric_hour"),
    )
    
    def __repr__(self) -> str:
        return f"<GitHubMetrics {self.metric_date} org={self.org_id}>"