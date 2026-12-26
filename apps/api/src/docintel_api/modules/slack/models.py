"""
Slack Database Models

Models for Slack workspaces, channels, messages, threads, attachments, and users.
All models support multi-tenancy with org_id and Row-Level Security (RLS).
"""

from datetime import datetime
from enum import Enum
from typing import Optional, List
from sqlalchemy import (
    Column, String, Text, DateTime, Boolean, Integer, 
    ForeignKey, JSON, Index, UniqueConstraint, CheckConstraint,
    event
)
from sqlalchemy.orm import relationship, declarative_base
from sqlalchemy.dialects.postgresql import UUID, JSONB, ENUM as PGEnum
import uuid

from docintel_api.kernel.database import Base
from docintel_api.modules.rbac.models import AuditLog

# Enums
class SlackChannelType(str, Enum):
    """Slack channel types"""
    PUBLIC = "public"
    PRIVATE = "private"
    DM = "dm"
    MPDM = "mpdm"


class SlackMessageType(str, Enum):
    """Slack message types"""
    MESSAGE = "message"
    BOT_MESSAGE = "bot_message"
    ME_MESSAGE = "me_message"
    SLACKBOT = "slackbot"


class SyncStatus(str, Enum):
    """Synchronization status"""
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    PARTIAL = "partial"
    PAUSED = "paused"


class SyncType(str, Enum):
    """Synchronization types"""
    INITIAL = "initial"
    INCREMENTAL = "incremental"
    REALTIME = "realtime"


# Models
class SlackWorkspace(Base):
    """
    Represents a connected Slack workspace.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Slack workspace ID
        workspace_name: Slack workspace name
        workspace_url: Slack workspace URL
        domain: Slack workspace domain
        access_token: Encrypted OAuth access token
        refresh_token: Encrypted OAuth refresh token
        token_expires_at: Token expiration timestamp
        bot_user_id: Bot user ID
        bot_scopes: Granted OAuth scopes
        team_icon: Workspace icon URL
        is_active: Whether the workspace is active
        connection_status: Connection status
        last_sync_at: Last successful sync timestamp
        last_sync_status: Last sync status
        sync_frequency: Sync frequency in hours
        error_message: Last error message
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "slack_workspaces"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Slack workspace identifiers
    workspace_id = Column(String(50), unique=True, nullable=False, index=True)
    workspace_name = Column(String(255), nullable=False)
    workspace_url = Column(String(512))
    domain = Column(String(100))
    
    # OAuth tokens (encrypted)
    access_token = Column(Text, nullable=False)
    refresh_token = Column(Text)
    token_expires_at = Column(DateTime(timezone=True))
    
    # Bot information
    bot_user_id = Column(String(50))
    bot_scopes = Column(JSONB)  # List of granted scopes
    
    # Workspace metadata
    team_icon = Column(JSONB)  # Workspace icon URLs
    
    # Connection status
    is_active = Column(Boolean, default=True, nullable=False)
    connection_status = Column(String(50), default="connected")
    
    # Sync information
    last_sync_at = Column(DateTime(timezone=True))
    last_sync_status = Column(PGEnum(SyncStatus, name="sync_status"))
    sync_frequency = Column(Integer, default=24)  # hours
    
    # Error tracking
    error_message = Column(Text)
    
    # Audit timestamps
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    channels = relationship("SlackChannel", back_populates="workspace", cascade="all, delete-orphan")
    users = relationship("SlackUser", back_populates="workspace", cascade="all, delete-orphan")
    sync_states = relationship("SlackSyncState", back_populates="workspace", cascade="all, delete-orphan")
    
    # Indexes
    __table_args__ = (
        Index("idx_slack_workspaces_org_active", "org_id", "is_active"),
        Index("idx_slack_workspaces_last_sync", "last_sync_at"),
        CheckConstraint("sync_frequency > 0", name="ck_slack_workspaces_sync_frequency"),
    )


class SlackChannel(Base):
    """
    Represents a Slack channel.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to SlackWorkspace
        channel_id: Slack channel ID
        channel_name: Channel name
        channel_type: Channel type (public/private/dm/mpdm)
        topic: Channel topic
        purpose: Channel purpose
        is_archived: Whether the channel is archived
        is_shared: Whether the channel is shared
        is_private: Whether the channel is private
        is_selected: Whether the channel is selected for sync
        member_count: Number of members
        last_message_at: Last message timestamp
        last_sync_at: Last sync timestamp
        created_at: Slack channel creation timestamp
        synced_at: Last sync timestamp in our system
        created_at_local: Creation timestamp in our system
        updated_at: Last update timestamp in our system
    """
    __tablename__ = "slack_channels"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("slack_workspaces.id"), nullable=False)
    
    # Slack channel identifiers
    channel_id = Column(String(50), nullable=False, index=True)
    channel_name = Column(String(255), nullable=False)
    channel_type = Column(PGEnum(SlackChannelType, name="slack_channel_type"))
    
    # Channel metadata
    topic = Column(Text)
    purpose = Column(Text)
    is_archived = Column(Boolean, default=False)
    is_shared = Column(Boolean, default=False)
    is_private = Column(Boolean, default=False)
    
    # Sync selection
    is_selected = Column(Boolean, default=False, index=True)
    member_count = Column(Integer, default=0)
    
    # Timestamps
    last_message_at = Column(DateTime(timezone=True))
    last_sync_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True))  # Slack creation time
    synced_at = Column(DateTime(timezone=True))
    
    # Audit timestamps
    created_at_local = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("SlackWorkspace", back_populates="channels")
    messages = relationship("SlackMessage", back_populates="channel", cascade="all, delete-orphan")
    
    # Constraints and indexes
    __table_args__ = (
        UniqueConstraint("workspace_id", "channel_id", name="uq_slack_channels_workspace_channel"),
        Index("idx_slack_channels_org_selected", "org_id", "is_selected"),
        Index("idx_slack_channels_type_selected", "channel_type", "is_selected"),
    )


class SlackUser(Base):
    """
    Represents a Slack user mapped to internal identity.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to SlackWorkspace
        slack_user_id: Slack user ID
        slack_username: Slack username
        display_name: Display name
        real_name: Real name
        email: Email address
        avatar_url: Avatar URL
        is_bot: Whether this is a bot user
        is_admin: Whether this user is a workspace admin
        is_owner: Whether this user is a workspace owner
        internal_user_id: Reference to internal user identity
        created_at: Slack user creation timestamp
        synced_at: Last sync timestamp
        created_at_local: Creation timestamp in our system
        updated_at: Last update timestamp in our system
    """
    __tablename__ = "slack_users"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("slack_workspaces.id"), nullable=False)
    
    # Slack user identifiers
    slack_user_id = Column(String(50), nullable=False, index=True)
    slack_username = Column(String(100))
    display_name = Column(String(255))
    real_name = Column(String(255))
    email = Column(String(255), index=True)
    avatar_url = Column(String(512))
    
    # User metadata
    is_bot = Column(Boolean, default=False)
    is_admin = Column(Boolean, default=False)
    is_owner = Column(Boolean, default=False)
    
    # Internal identity mapping
    internal_user_id = Column(UUID(as_uuid=True))  # Reference to identity.users
    
    # Timestamps
    created_at = Column(DateTime(timezone=True))  # Slack creation time
    synced_at = Column(DateTime(timezone=True))
    
    # Audit timestamps
    created_at_local = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("SlackWorkspace", back_populates="users")
    
    # Constraints and indexes
    __table_args__ = (
        UniqueConstraint("workspace_id", "slack_user_id", name="uq_slack_users_workspace_user"),
        Index("idx_slack_users_email", "email"),
    )


class SlackMessage(Base):
    """
    Represents a Slack message.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to SlackWorkspace
        channel_id: Reference to SlackChannel
        message_id: Slack message ID (timestamp)
        user_id: Reference to SlackUser who sent the message
        message_type: Message type
        text: Message text
        raw_text: Raw message text
        permalink: Message permalink
        timestamp: Message timestamp
        created_at: Slack message creation timestamp
        synced_at: Last sync timestamp
        created_at_local: Creation timestamp in our system
        updated_at: Last update timestamp in our system
    """
    __tablename__ = "slack_messages"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("slack_workspaces.id"), nullable=False)
    channel_id = Column(UUID(as_uuid=True), ForeignKey("slack_channels.id"), nullable=False)
    user_id = Column(UUID(as_uuid=True), ForeignKey("slack_users.id"))
    
    # Slack message identifiers
    message_id = Column(String(50), nullable=False, index=True)
    message_type = Column(PGEnum(SlackMessageType, name="slack_message_type"))
    
    # Message content
    text = Column(Text)
    raw_text = Column(Text)  # Including mentions, formatting
    permalink = Column(String(512))
    
    # Timestamps
    timestamp = Column(String(50))  # Slack timestamp format
    created_at = Column(DateTime(timezone=True))  # Slack creation time
    synced_at = Column(DateTime(timezone=True))
    
    # Audit timestamps
    created_at_local = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    channel = relationship("SlackChannel", back_populates="messages")
    thread = relationship("SlackThread", back_populates="parent_message", uselist=False)
    attachments = relationship("SlackAttachment", back_populates="message", cascade="all, delete-orphan")
    
    # Constraints and indexes
    __table_args__ = (
        UniqueConstraint("channel_id", "message_id", name="uq_slack_messages_channel_message"),
        Index("idx_slack_messages_timestamp", "created_at"),
        Index("idx_slack_messages_user", "user_id"),
        FullTextSearchIndex("idx_slack_messages_text", "text"),  # For full-text search
    )


class SlackThread(Base):
    """
    Represents a Slack thread.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to SlackWorkspace
        channel_id: Reference to SlackChannel
        parent_message_id: Reference to SlackMessage (thread parent)
        thread_id: Slack thread ID
        reply_count: Number of replies
        reply_users_count: Number of unique users who replied
        last_reply_at: Last reply timestamp
        is_subscribed: Whether subscribed to thread updates
        synced_at: Last sync timestamp
        created_at_local: Creation timestamp in our system
        updated_at: Last update timestamp in our system
    """
    __tablename__ = "slack_threads"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("slack_workspaces.id"), nullable=False)
    channel_id = Column(UUID(as_uuid=True), ForeignKey("slack_channels.id"), nullable=False)
    parent_message_id = Column(UUID(as_uuid=True), ForeignKey("slack_messages.id"), nullable=False, unique=True)
    
    # Thread metadata
    thread_id = Column(String(50))
    reply_count = Column(Integer, default=0)
    reply_users_count = Column(Integer, default=0)
    last_reply_at = Column(DateTime(timezone=True))
    is_subscribed = Column(Boolean, default=False)
    
    # Timestamps
    synced_at = Column(DateTime(timezone=True))
    
    # Audit timestamps
    created_at_local = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    parent_message = relationship("SlackMessage", back_populates="thread")
    
    # Constraints and indexes
    __table_args__ = (
        Index("idx_slack_threads_reply_count", "reply_count"),
        Index("idx_slack_threads_last_reply", "last_reply_at"),
    )


class SlackAttachment(Base):
    """
    Represents a Slack file attachment.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to SlackWorkspace
        channel_id: Reference to SlackChannel
        message_id: Reference to SlackMessage
        attachment_id: Slack attachment ID
        file_id: Slack file ID
        filename: Original filename
        file_type: File type/MIME type
        file_size: File size in bytes
        file_url: File URL
        permalink: File permalink
        thumb_url: Thumbnail URL
        title: Attachment title
        description: Attachment description
        is_external: Whether the file is external
        external_url: External file URL
        is_public: Whether the file is publicly accessible
        mimetype: File MIME type
        pretty_type: Pretty file type description
        document_id: Reference to processed document in the pipeline
        synced_at: Last sync timestamp
        created_at_local: Creation timestamp in our system
        updated_at: Last update timestamp in our system
    """
    __tablename__ = "slack_attachments"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("slack_workspaces.id"), nullable=False)
    channel_id = Column(UUID(as_uuid=True), ForeignKey("slack_channels.id"), nullable=False)
    message_id = Column(UUID(as_uuid=True), ForeignKey("slack_messages.id"), nullable=False)
    
    # Slack file identifiers
    attachment_id = Column(String(50), nullable=False, index=True)
    file_id = Column(String(50))
    
    # File metadata
    filename = Column(String(512))
    file_type = Column(String(100))
    file_size = Column(Integer)
    file_url = Column(String(512))
    permalink = Column(String(512))
    thumb_url = Column(String(512))
    title = Column(String(512))
    description = Column(Text)
    
    # External files
    is_external = Column(Boolean, default=False)
    external_url = Column(String(512))
    is_public = Column(Boolean, default=False)
    
    # File type information
    mimetype = Column(String(100))
    pretty_type = Column(String(100))
    
    # Pipeline integration
    document_id = Column(UUID(as_uuid=True))  # Reference to documents.document
    
    # Timestamps
    synced_at = Column(DateTime(timezone=True))
    
    # Audit timestamps
    created_at_local = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    message = relationship("SlackMessage", back_populates="attachments")
    
    # Constraints and indexes
    __table_args__ = (
        UniqueConstraint("message_id", "attachment_id", name="uq_slack_attachments_message_attachment"),
        Index("idx_slack_attachments_file_id", "file_id"),
        Index("idx_slack_attachments_document", "document_id"),
    )


class SlackSyncState(Base):
    """
    Represents synchronization state for Slack resources.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to SlackWorkspace
        resource_type: Type of resource being synced
        resource_id: Resource identifier
        sync_type: Type of synchronization
        sync_status: Current synchronization status
        items_processed: Number of items processed
        items_total: Total number of items to process
        started_at: Sync start timestamp
        completed_at: Sync completion timestamp
        error_message: Error message if failed
        cursor: Position cursor for incremental sync
        metadata: Additional sync metadata
        created_at_local: Creation timestamp in our system
        updated_at: Last update timestamp in our system
    """
    __tablename__ = "slack_sync_states"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("slack_workspaces.id"), nullable=False)
    
    # Sync metadata
    resource_type = Column(String(50), nullable=False, index=True)  # 'channel', 'messages', 'files', etc.
    resource_id = Column(String(50), index=True)
    sync_type = Column(PGEnum(SyncType, name="sync_type"))
    sync_status = Column(PGEnum(SyncStatus, name="sync_status"), nullable=False, index=True)
    
    # Progress tracking
    items_processed = Column(Integer, default=0)
    items_total = Column(Integer, default=0)
    started_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))
    
    # Error handling
    error_message = Column(Text)
    
    # Incremental sync state
    cursor = Column(String(255))  # Slack cursor for pagination
    
    # Additional metadata
    metadata = Column(JSONB)
    
    # Audit timestamps
    created_at_local = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("SlackWorkspace", back_populates="sync_states")
    
    # Constraints and indexes
    __table_args__ = (
        Index("idx_slack_sync_states_workspace_resource", "workspace_id", "resource_type", "resource_id"),
        Index("idx_slack_sync_states_status", "sync_status"),
    )


# Full-text search index helper
def FullTextSearchIndex(name, *columns):
    """Helper for creating full-text search indexes"""
    return Index(name, *columns, postgresql_using="gin")


# Audit log triggers
@event.listens_for(SlackWorkspace, "after_insert")
def log_workspace_creation(mapper, connection, target):
    """Log workspace creation to audit log"""
    audit_log = AuditLog(
        org_id=target.org_id,
        action="slack.workspace.created",
        resource_type="slack_workspace",
        resource_id=str(target.id),
        details={
            "workspace_id": target.workspace_id,
            "workspace_name": target.workspace_name
        },
        performed_by=target.org_id  # System action
    )
    connection.add(audit_log)


@event.listens_for(SlackChannel, "after_update")
def log_channel_selection(mapper, connection, target):
    """Log channel selection changes to audit log"""
    if 'is_selected' in target.__dict__:
        audit_log = AuditLog(
            org_id=target.org_id,
            action="slack.channel.selection_changed",
            resource_type="slack_channel",
            resource_id=str(target.id),
            details={
                "channel_id": target.channel_id,
                "is_selected": target.is_selected
            },
            performed_by=target.org_id  # System action
        )
        connection.add(audit_log)