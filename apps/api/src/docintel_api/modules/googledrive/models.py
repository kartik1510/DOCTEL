"""Google Drive database models.

Per Sprint 9 requirements for Google Drive MCP Connector.
Implements connection management, drive/folder tracking, sync status, 
and webhook handling for Google Drive and Shared Drives.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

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


class GoogleDriveConnectionStatus(str):
    """Status of Google Drive connection."""
    ACTIVE = "active"
    INACTIVE = "inactive"
    EXPIRED = "expired"
    ERROR = "error"


class GoogleDriveType(str):
    """Type of Google Drive."""
    MY_DRIVE = "my_drive"
    SHARED_DRIVE = "shared_drive"


class GoogleDriveSyncStatus(str):
    """Status of folder/file synchronization."""
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PARTIAL = "partial"


class GoogleDriveFileType(str):
    """Types of Google Drive files to ingest."""
    GOOGLE_DOC = "google_doc"
    GOOGLE_SHEET = "google_sheet"
    GOOGLE_SLIDES = "google_slides"
    PDF = "pdf"
    DOCX = "docx"
    PPTX = "pptx"
    XLSX = "xlsx"
    TXT = "txt"
    MARKDOWN = "markdown"
    IMAGE = "image"


GITHUB_CONNECTION_STATUSES = [
    GoogleDriveConnectionStatus.ACTIVE,
    GoogleDriveConnectionStatus.INACTIVE,
    GoogleDriveConnectionStatus.EXPIRED,
    GoogleDriveConnectionStatus.ERROR,
]

GOOGLE_DRIVE_TYPES = [
    GoogleDriveType.MY_DRIVE,
    GoogleDriveType.SHARED_DRIVE,
]

GOOGLE_DRIVE_SYNC_STATUSES = [
    GoogleDriveSyncStatus.PENDING,
    GoogleDriveSyncStatus.RUNNING,
    GoogleDriveSyncStatus.SUCCESS,
    GoogleDriveSyncStatus.FAILED,
    GoogleDriveSyncStatus.CANCELLED,
    GoogleDriveSyncStatus.PARTIAL,
]

GOOGLE_DRIVE_FILE_TYPES = [
    GoogleDriveFileType.GOOGLE_DOC,
    GoogleDriveFileType.GOOGLE_SHEET,
    GoogleDriveFileType.GOOGLE_SLIDES,
    GoogleDriveFileType.PDF,
    GoogleDriveFileType.DOCX,
    GoogleDriveFileType.PPTX,
    GoogleDriveFileType.XLSX,
    GoogleDriveFileType.TXT,
    GoogleDriveFileType.MARKDOWN,
    GoogleDriveFileType.IMAGE,
]


# =============================================================================
# Models
# =============================================================================


class GoogleDriveConnection(Base, TimestampMixin):
    """Represents a Google Drive OAuth connection for an organization."""
    
    __tablename__ = "google_drive_connections"
    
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
    
    # Google OAuth data
    google_user_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    google_email: Mapped[str] = mapped_column(String(255), nullable=False)
    google_name: Mapped[str] = mapped_column(String(255), nullable=False)
    google_picture_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    
    # OAuth tokens (encrypted at application level)
    access_token: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token: Mapped[str] = mapped_column(Text, nullable=False)
    token_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    
    # Connection status
    status: Mapped[str] = mapped_column(
        Enum(*GITHUB_CONNECTION_STATUSES, name="google_drive_connection_status"),
        default=GoogleDriveConnectionStatus.ACTIVE,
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
    drives: Mapped[list["GoogleDrive"]] = relationship(
        "GoogleDrive",
        back_populates="connection",
        cascade="all, delete-orphan",
    )
    webhooks: Mapped[list["GoogleDriveWebhook"]] = relationship(
        "GoogleDriveWebhook",
        back_populates="connection",
        cascade="all, delete-orphan",
    )
    
    def __repr__(self) -> str:
        return f"<GoogleDriveConnection {self.google_email} ({self.status})>"


class GoogleDrive(Base, TimestampMixin):
    """Represents a Google Drive (My Drive or Shared Drive)."""
    
    __tablename__ = "google_drives"
    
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
        ForeignKey("google_drive_connections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    
    # Google Drive identifiers
    google_drive_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        unique=True,
        index=True,
    )
    drive_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
    )
    drive_type: Mapped[str] = mapped_column(
        Enum(*GOOGLE_DRIVE_TYPES, name="google_drive_type"),
        nullable=False,
        index=True,
    )
    
    # Drive configuration
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sync_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    auto_sync_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    
    # Sync settings
    sync_interval_hours: Mapped[int] = mapped_column(Integer, default=24, nullable=False)
    
    # Drive metadata
    created_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Webhook configuration
    webhook_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    
    # Change token for incremental sync
    start_page_token: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_change_token: Mapped[str | None] = mapped_column(String(255), nullable=True)
    
    # Error tracking
    last_sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_sync_error_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Sync timing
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
    
    # Relationships
    connection: Mapped["GoogleDriveConnection"] = relationship(
        "GoogleDriveConnection",
        back_populates="drives",
    )
    folders: Mapped[list["GoogleDriveFolder"]] = relationship(
        "GoogleDriveFolder",
        back_populates="drive",
        cascade="all, delete-orphan",
    )
    sync_history: Mapped[list["GoogleDriveSyncHistory"]] = relationship(
        "GoogleDriveSyncHistory",
        back_populates="drive",
        cascade="all, delete-orphan",
    )
    webhook: Mapped["GoogleDriveWebhook"] = relationship(
        "GoogleDriveWebhook",
        back_populates="drive",
        uselist=False,
        cascade="all, delete-orphan",
    )
    
    # Indexes
    __table_args__ = (
        Index("idx_google_drive_org_connection", "org_id", "connection_id"),
        Index("idx_google_drive_type_status", "drive_type", "is_active"),
    )
    
    def __repr__(self) -> str:
        return f"<GoogleDrive {self.drive_name} ({self.drive_type})>"


class GoogleDriveFolder(Base, TimestampMixin):
    """Represents a folder selected for synchronization."""
    
    __tablename__ = "google_drive_folders"
    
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
    
    # Foreign keys
    drive_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("google_drives.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    
    # Google Drive folder identifiers
    google_folder_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )
    folder_name: Mapped[str] = mapped_column(String(255), nullable=False)
    folder_path: Mapped[str] = mapped_column(Text, nullable=True)
    
    # Folder configuration
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sync_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    
    # Sync status
    sync_status: Mapped[str] = mapped_column(
        Enum(*GOOGLE_DRIVE_SYNC_STATUSES, name="google_drive_sync_status"),
        default=GoogleDriveSyncStatus.PENDING,
        nullable=False,
        index=True,
    )
    
    # Sync progress
    total_files: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    synced_files: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_files: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Sync timing
    last_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # File types to sync
    sync_file_types: Mapped[list[str]] = mapped_column(
        JSONB,
        default=list,
        nullable=False,
    )
    
    # Error tracking
    last_sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_sync_error_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Folder metadata
    created_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    modified_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Relationships
    drive: Mapped["GoogleDrive"] = relationship(
        "GoogleDrive",
        back_populates="folders",
    )
    
    # Indexes
    __table_args__ = (
        Index("idx_google_folder_drive_sync", "drive_id", "sync_status"),
        Index("idx_google_folder_google_id", "google_folder_id", "drive_id"),
    )
    
    def __repr__(self) -> str:
        return f"<GoogleDriveFolder {self.folder_name} ({self.sync_status})>"


class GoogleDriveFileSync(Base, TimestampMixin):
    """Tracks synchronization state for individual files."""
    
    __tablename__ = "google_drive_file_sync"
    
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
    
    # Foreign keys
    folder_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("google_drive_folders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    
    # Google Drive file identifiers
    google_file_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # File versions
    google_version_id: Mapped[str] = mapped_column(String(100), nullable=False)
    md5_checksum: Mapped[str | None] = mapped_column(String(100), nullable=True)
    
    # Document mapping
    docintel_document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
        index=True,
    )
    
    # Sync status
    sync_status: Mapped[str] = mapped_column(
        Enum(*GOOGLE_DRIVE_SYNC_STATUSES, name="google_drive_sync_status"),
        default=GoogleDriveSyncStatus.PENDING,
        nullable=False,
        index=True,
    )
    
    # Sync timing
    last_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_successful_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Download tracking
    downloaded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    download_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Error tracking
    last_sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_sync_error_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # File metadata
    created_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    modified_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    modified_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Webhook tracking
    last_webhook_event_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_webhook_event_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    
    # Indexes
    __table_args__ = (
        Index("idx_google_file_folder_sync", "folder_id", "sync_status"),
        Index("idx_google_file_google_id", "google_file_id", "folder_id"),
        Index("idx_google_file_docintel_id", "docintel_document_id"),
    )
    
    def __repr__(self) -> str:
        return f"<GoogleDriveFileSync {self.file_name} ({self.sync_status})>"


class GoogleDriveSyncHistory(Base, TimestampMixin):
    """Tracks synchronization history for drives and folders."""
    
    __tablename__ = "google_drive_sync_history"
    
    # Primary key
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    
    # Foreign key to drive
    drive_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("google_drives.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    
    # Optional foreign key to folder (null for drive-wide sync)
    folder_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("google_drive_folders.id", ondelete="CASCADE"),
        nullable=True,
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
        Enum(*GOOGLE_DRIVE_SYNC_STATUSES, name="google_drive_sync_status"),
        default=GoogleDriveSyncStatus.PENDING,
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
    
    # Trigger information
    triggered_by: Mapped[str | None] = mapped_column(String(50), nullable=True)  # 'system', 'webhook', 'user'
    triggered_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
    )
    webhook_event_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    
    # Change token used
    start_page_token: Mapped[str | None] = mapped_column(String(255), nullable=True)
    
    # Error information
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_details: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB,
        nullable=True,
    )
    
    # Retry information
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_retry: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    
    # Relationships
    drive: Mapped["GoogleDrive"] = relationship(
        "GoogleDrive",
        back_populates="sync_history",
    )
    
    # Indexes
    __table_args__ = (
        Index("idx_google_sync_drive_status", "drive_id", "status"),
        Index("idx_google_sync_folder_status", "folder_id", "status"),
        Index("idx_google_sync_type_status", "sync_type", "status"),
        Index("idx_google_sync_started_at", "started_at"),
    )
    
    def __repr__(self) -> str:
        return f"<GoogleDriveSyncHistory {self.sync_type} ({self.status})>"


class GoogleDriveWebhook(Base, TimestampMixin):
    """Manages Google Drive webhook configurations."""
    
    __tablename__ = "google_drive_webhooks"
    
    # Primary key
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    
    # Foreign keys
    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("google_drive_connections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    drive_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("google_drives.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    
    # Webhook configuration
    webhook_id: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    webhook_url: Mapped[str] = mapped_column(String(512), nullable=False)
    webhook_channel_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    webhook_channel_token: Mapped[str | None] = mapped_column(String(100), nullable=True)
    
    # Webhook resource ID
    resource_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    resource_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    
    # Webhook events
    events: Mapped[list[str]] = mapped_column(
        JSONB,
        default=list,
        nullable=False,
    )  # ['files', 'changes']
    
    # Webhook expiration
    expiration: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Webhook status
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_notification_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_notification_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    
    # Delivery statistics
    total_notifications: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    successful_notifications: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_notifications: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Error tracking
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    
    # Relationships
    connection: Mapped["GoogleDriveConnection"] = relationship(
        "GoogleDriveConnection",
        back_populates="webhooks",
    )
    drive: Mapped["GoogleDrive"] = relationship(
        "GoogleDrive",
        back_populates="webhook",
    )
    
    def __repr__(self) -> str:
        return f"<GoogleDriveWebhook {self.webhook_id} ({'active' if self.is_active else 'inactive'})>"


class GoogleDriveMetrics(Base, TimestampMixin):
    """Tracks Google Drive integration metrics."""
    
    __tablename__ = "google_drive_metrics"
    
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
    
    # Drive metrics
    active_drives: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_drives: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    my_drive_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shared_drive_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Folder metrics
    active_folders: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_folders: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Sync metrics
    syncs_completed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    syncs_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    syncs_cancelled: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    initial_syncs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    incremental_syncs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    webhook_syncs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # File metrics
    files_indexed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    files_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    files_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Performance metrics
    avg_sync_duration_seconds: Mapped[float | None] = mapped_column(
        Integer,
        nullable=True,
    )
    avg_webhook_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_download_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    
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
        Index("idx_google_metrics_org_date", "org_id", "metric_date"),
        Index("idx_google_metrics_date_hour", "metric_date", "metric_hour"),
    )
    
    def __repr__(self) -> str:
        return f"<GoogleDriveMetrics {self.metric_date} org={self.org_id}>"