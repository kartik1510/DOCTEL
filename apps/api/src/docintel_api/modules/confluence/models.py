"""
Confluence Database Models

Models for Confluence workspaces, spaces, pages, blog posts, comments, attachments, and users.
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
from sqlalchemy.orm import relationship
from sqlalchemy.dialects.postgresql import UUID, JSONB, ENUM as PGEnum
import uuid

from docintel_api.kernel.database import Base


# Enums
class ConfluenceSpaceType(str, Enum):
    """Confluence space types"""
    GLOBAL = "global"
    PERSONAL = "personal"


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
class ConfluenceWorkspace(Base):
    """
    Represents a connected Confluence workspace (site).
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Confluence workspace/site ID
        workspace_name: Confluence workspace name
        workspace_url: Confluence workspace URL
        cloud_id: Confluence Cloud ID
        access_token: Encrypted OAuth access token
        refresh_token: Encrypted OAuth refresh token
        token_expires_at: Token expiration timestamp
        scopes: Granted OAuth scopes
        avatar_url: Workspace avatar URL
        is_active: Whether the workspace is active
        connection_status: Connection status
        last_sync_at: Last successful sync timestamp
        last_sync_status: Last sync status
        sync_frequency: Sync frequency in hours
        error_message: Last error message
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "confluence_workspaces"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Confluence workspace identifiers
    workspace_id = Column(String(50), unique=True, nullable=False, index=True)
    workspace_name = Column(String(255), nullable=False)
    workspace_url = Column(String(512))
    cloud_id = Column(String(100))  # Confluence Cloud ID
    
    # OAuth tokens (encrypted)
    access_token = Column(Text, nullable=False)
    refresh_token = Column(Text)
    token_expires_at = Column(DateTime)
    scopes = Column(JSONB)  # OAuth scopes granted
    
    # Workspace metadata
    avatar_url = Column(String(512))
    timezone = Column(String(50))
    locale = Column(String(10))
    
    # Connection state
    is_active = Column(Boolean, default=True, nullable=False)
    connection_status = Column(String(50), default="connected")
    
    # Synchronization state
    last_sync_at = Column(DateTime)
    last_sync_status = Column(String(50))
    sync_frequency = Column(Integer, default=24)  # hours
    sync_enabled = Column(Boolean, default=True)
    
    # Error handling
    error_message = Column(Text)
    error_count = Column(Integer, default=0)
    last_error_at = Column(DateTime)
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    spaces = relationship("ConfluenceSpace", back_populates="workspace", cascade="all, delete-orphan")
    users = relationship("ConfluenceUser", back_populates="workspace", cascade="all, delete-orphan")
    sync_states = relationship("ConfluenceSyncState", back_populates="workspace", cascade="all, delete-orphan")
    
    # Indexes
    __table_args__ = (
        Index('ix_confluence_workspaces_org_active', 'org_id', 'is_active'),
        Index('ix_confluence_workspaces_last_sync', 'last_sync_at'),
        CheckConstraint('sync_frequency > 0', name='check_confluence_sync_frequency_positive'),
    )


class ConfluenceSpace(Base):
    """
    Represents a Confluence space.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Confluence workspace
        space_id: Confluence space ID
        space_key: Space key
        space_name: Space name
        description: Space description
        space_type: Space type (global/personal)
        homepage_id: Homepage page ID
        url: Space URL
        avatar_url: Space avatar URL
        is_selected: Whether space is selected for sync
        pages_count: Number of pages in space
        blog_posts_count: Number of blog posts in space
        last_page_sync_at: Last page sync timestamp
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "confluence_spaces"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False)
    
    # Confluence space identifiers
    space_id = Column(String(50), nullable=False)
    space_key = Column(String(20), nullable=False)
    space_name = Column(String(255), nullable=False)
    description = Column(Text)
    space_type = Column(PGEnum(ConfluenceSpaceType, name='confluence_space_type'))
    
    # Space metadata
    homepage_id = Column(String(50))
    url = Column(String(512))
    avatar_url = Column(String(512))
    icon = Column(JSONB)  # Space icon data
    
    # Synchronization state
    is_selected = Column(Boolean, default=False, nullable=False)
    pages_count = Column(Integer, default=0)
    blog_posts_count = Column(Integer, default=0)
    last_page_sync_at = Column(DateTime)
    sync_enabled = Column(Boolean, default=True)
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("ConfluenceWorkspace", back_populates="spaces")
    pages = relationship("ConfluencePage", back_populates="space", cascade="all, delete-orphan")
    blog_posts = relationship("ConfluenceBlogPost", back_populates="space", cascade="all, delete-orphan")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'space_id', name='uq_confluence_space_workspace'),
        UniqueConstraint('workspace_id', 'space_key', name='uq_confluence_space_key'),
        Index('ix_confluence_spaces_org_selected', 'org_id', 'is_selected'),
        Index('ix_confluence_spaces_last_sync', 'last_page_sync_at'),
    )


class ConfluencePage(Base):
    """
    Represents a Confluence page.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Confluence workspace
        space_id: Reference to Confluence space
        page_id: Confluence page ID
        page_title: Page title
        content: Page content (storage format)
        content_format: Content format (storage, view, wiki, etc.)
        status: Page status (current, trashed, historical)
        parent_page_id: Parent page ID
        parent_page_title: Parent page title
        author_account_id: Page author account ID
        author_name: Page author name
        created_date: Page creation date
        updated_date: Page last update date
        version: Page version number
        labels: Page labels
        attachments_count: Number of attachments
        comments_count: Number of comments
        child_pages_count: Number of child pages
        document_id: Reference to processed document
        is_synced: Whether page content is synced
        last_sync_at: Last sync timestamp
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "confluence_pages"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False)
    space_id = Column(UUID(as_uuid=True), ForeignKey('confluence_spaces.id', ondelete='CASCADE'))
    
    # Confluence page identifiers
    page_id = Column(String(50), nullable=False)
    page_title = Column(String(512), nullable=False)
    content = Column(Text)
    content_format = Column(String(50), default="storage")
    
    # Page metadata
    status = Column(String(50), default="current")  # current, trashed, historical
    parent_page_id = Column(String(50))
    parent_page_title = Column(String(512))
    
    # Page author
    author_account_id = Column(String(50), nullable=False)
    author_name = Column(String(255), nullable=False)
    author_email = Column(String(255))
    
    # Dates
    created_date = Column(DateTime, nullable=False)
    updated_date = Column(DateTime, nullable=False)
    
    # Versioning
    version = Column(Integer, default=1)
    
    # Page properties
    labels = Column(JSONB)  # Array of labels
    content_type = Column(String(50))  # page, comment, attachment
    
    # Counts
    attachments_count = Column(Integer, default=0)
    comments_count = Column(Integer, default=0)
    child_pages_count = Column(Integer, default=0)
    
    # Document pipeline integration
    document_id = Column(UUID(as_uuid=True))
    is_synced = Column(Boolean, default=False)
    last_sync_at = Column(DateTime)
    
    # Full-text search
    search_vector = Column(String)  # For full-text search
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("ConfluenceWorkspace")
    space = relationship("ConfluenceSpace", back_populates="pages")
    comments = relationship("ConfluenceComment", back_populates="page", cascade="all, delete-orphan")
    attachments = relationship("ConfluenceAttachment", back_populates="page", cascade="all, delete-orphan")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'page_id', name='uq_confluence_page_workspace'),
        Index('ix_confluence_pages_org_space', 'org_id', 'space_id'),
        Index('ix_confluence_pages_status', 'status'),
        Index('ix_confluence_pages_updated', 'updated_date'),
        Index('ix_confluence_pages_created', 'created_date'),
        Index('ix_confluence_pages_synced', 'is_synced'),
        Index('ix_confluence_pages_parent', 'parent_page_id'),
    )


class ConfluenceBlogPost(Base):
    """
    Represents a Confluence blog post.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Confluence workspace
        space_id: Reference to Confluence space
        blog_id: Confluence blog post ID
        blog_title: Blog post title
        content: Blog post content
        content_format: Content format
        author_account_id: Author account ID
        author_name: Author name
        created_date: Creation date
        updated_date: Last update date
        version: Version number
        labels: Blog post labels
        attachments_count: Number of attachments
        comments_count: Number of comments
        document_id: Reference to processed document
        is_synced: Whether content is synced
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "confluence_blog_posts"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False)
    space_id = Column(UUID(as_uuid=True), ForeignKey('confluence_spaces.id', ondelete='CASCADE'))
    
    # Confluence blog post identifiers
    blog_id = Column(String(50), nullable=False)
    blog_title = Column(String(512), nullable=False)
    content = Column(Text)
    content_format = Column(String(50), default="storage")
    
    # Blog post author
    author_account_id = Column(String(50), nullable=False)
    author_name = Column(String(255), nullable=False)
    author_email = Column(String(255))
    
    # Dates
    created_date = Column(DateTime, nullable=False)
    updated_date = Column(DateTime, nullable=False)
    
    # Versioning
    version = Column(Integer, default=1)
    
    # Blog post properties
    labels = Column(JSONB)
    
    # Counts
    attachments_count = Column(Integer, default=0)
    comments_count = Column(Integer, default=0)
    
    # Document pipeline integration
    document_id = Column(UUID(as_uuid=True))
    is_synced = Column(Boolean, default=False)
    
    # Full-text search
    search_vector = Column(String)
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("ConfluenceWorkspace")
    space = relationship("ConfluenceSpace", back_populates="blog_posts")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'blog_id', name='uq_confluence_blog_workspace'),
        Index('ix_confluence_blogs_org_space', 'org_id', 'space_id'),
        Index('ix_confluence_blogs_updated', 'updated_date'),
        Index('ix_confluence_blogs_synced', 'is_synced'),
    )


class ConfluenceComment(Base):
    """
    Represents a Confluence comment.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Confluence workspace
        page_id: Reference to Confluence page (if comment on page)
        blog_id: Reference to Confluence blog post (if comment on blog)
        comment_id: Confluence comment ID
        content: Comment content
        content_format: Content format
        author_account_id: Comment author account ID
        author_name: Comment author name
        created_date: Comment creation date
        updated_date: Comment last update date
        is_internal: Whether comment is internal
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "confluence_comments"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False)
    page_id = Column(UUID(as_uuid=True), ForeignKey('confluence_pages.id', ondelete='CASCADE'))
    blog_id = Column(UUID(as_uuid=True), ForeignKey('confluence_blog_posts.id', ondelete='CASCADE'))
    
    # Confluence comment identifiers
    comment_id = Column(String(50), nullable=False)
    content = Column(Text, nullable=False)
    content_format = Column(String(50), default="storage")
    
    # Comment author
    author_account_id = Column(String(50), nullable=False)
    author_name = Column(String(255), nullable=False)
    author_email = Column(String(255))
    
    # Dates
    created_date = Column(DateTime, nullable=False)
    updated_date = Column(DateTime)
    
    # Comment properties
    is_internal = Column(Boolean, default=False)
    
    # Full-text search
    search_vector = Column(String)
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("ConfluenceWorkspace")
    page = relationship("ConfluencePage", back_populates="comments")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'comment_id', name='uq_confluence_comment_workspace'),
        Index('ix_confluence_comments_page', 'page_id'),
        Index('ix_confluence_comments_blog', 'blog_id'),
        Index('ix_confluence_comments_author', 'author_account_id'),
        Index('ix_confluence_comments_created', 'created_date'),
    )


class ConfluenceAttachment(Base):
    """
    Represents a Confluence attachment.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Confluence workspace
        page_id: Reference to Confluence page
        blog_id: Reference to Confluence blog post
        attachment_id: Confluence attachment ID
        filename: Attachment filename
        media_type: MIME media type
        size: Attachment size in bytes
        url: Attachment URL
        download_url: Download URL
        thumbnail_url: Thumbnail URL
        author_account_id: Uploader account ID
        author_name: Uploader name
        created_date: Upload date
        document_id: Reference to processed document
        is_processed: Whether attachment is processed
        processing_status: Processing status
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "confluence_attachments"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False)
    page_id = Column(UUID(as_uuid=True), ForeignKey('confluence_pages.id', ondelete='CASCADE'))
    blog_id = Column(UUID(as_uuid=True), ForeignKey('confluence_blog_posts.id', ondelete='CASCADE'))
    
    # Confluence attachment identifiers
    attachment_id = Column(String(50), nullable=False)
    filename = Column(String(512), nullable=False)
    media_type = Column(String(100))
    size = Column(Integer)
    
    # URLs
    url = Column(String(512), nullable=False)
    download_url = Column(String(512))
    thumbnail_url = Column(String(512))
    
    # Uploader
    author_account_id = Column(String(50), nullable=False)
    author_name = Column(String(255), nullable=False)
    author_email = Column(String(255))
    
    # Processing state
    document_id = Column(UUID(as_uuid=True))
    is_processed = Column(Boolean, default=False)
    processing_status = Column(String(50))
    processing_error = Column(Text)
    
    # Dates
    created_date = Column(DateTime, nullable=False)
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("ConfluenceWorkspace")
    page = relationship("ConfluencePage", back_populates="attachments")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'attachment_id', name='uq_confluence_attachment_workspace'),
        Index('ix_confluence_attachments_page', 'page_id'),
        Index('ix_confluence_attachments_blog', 'blog_id'),
        Index('ix_confluence_attachments_processed', 'is_processed'),
        Index('ix_confluence_attachments_document', 'document_id'),
    )


class ConfluenceUser(Base):
    """
    Represents a Confluence user.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Confluence workspace
        account_id: Confluence account ID
        display_name: User display name
        email: User email
        timezone: User timezone
        locale: User locale
        avatar_url: Avatar URL
        is_active: Whether user is active
        internal_user_id: Reference to internal user
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "confluence_users"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False)
    
    # Confluence user identifiers
    account_id = Column(String(50), nullable=False)
    display_name = Column(String(255), nullable=False)
    email = Column(String(255))
    
    # User metadata
    timezone = Column(String(50))
    locale = Column(String(10))
    avatar_url = Column(String(512))
    
    # User state
    is_active = Column(Boolean, default=True, nullable=False)
    
    # Internal mapping
    internal_user_id = Column(UUID(as_uuid=True))
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("ConfluenceWorkspace", back_populates="users")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'account_id', name='uq_confluence_user_workspace'),
        Index('ix_confluence_users_email', 'email'),
        Index('ix_confluence_users_internal', 'internal_user_id'),
        CheckConstraint('email IS NULL OR email LIKE \'%@%\'', name='check_confluence_user_email_format'),
    )


class ConfluenceSyncState(Base):
    """
    Represents synchronization state for Confluence workspaces.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Confluence workspace
        sync_type: Type of synchronization
        status: Synchronization status
        started_at: Sync start time
        completed_at: Sync completion time
        spaces_synced: Number of spaces synced
        pages_synced: Number of pages synced
        blog_posts_synced: Number of blog posts synced
        comments_synced: Number of comments synced
        attachments_synced: Number of attachments synced
        users_synced: Number of users synced
        errors_count: Number of errors encountered
        last_cursor: Last cursor position for incremental sync
        error_message: Error message if failed
        metadata: Additional sync metadata
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "confluence_sync_states"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False)
    
    # Sync configuration
    sync_type = Column(PGEnum(SyncType, name='confluence_sync_type'), nullable=False)
    status = Column(PGEnum(SyncStatus, name='confluence_sync_status'), nullable=False)
    
    # Timestamps
    started_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime)
    estimated_completion = Column(DateTime)
    
    # Sync statistics
    spaces_synced = Column(Integer, default=0)
    pages_synced = Column(Integer, default=0)
    blog_posts_synced = Column(Integer, default=0)
    comments_synced = Column(Integer, default=0)
    attachments_synced = Column(Integer, default=0)
    users_synced = Column(Integer, default=0)
    
    # Progress tracking
    total_items = Column(Integer)
    processed_items = Column(Integer, default=0)
    progress_percentage = Column(Integer, default=0)
    
    # Error handling
    errors_count = Column(Integer, default=0)
    last_cursor = Column(String)  # For incremental sync
    error_message = Column(Text)
    retry_count = Column(Integer, default=0)
    
    # Additional metadata
    metadata = Column(JSONB)
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("ConfluenceWorkspace", back_populates="sync_states")
    
    # Indexes and constraints
    __table_args__ = (
        Index('ix_confluence_sync_states_workspace', 'workspace_id'),
        Index('ix_confluence_sync_states_status', 'status'),
        Index('ix_confluence_sync_states_started', 'started_at'),
        Index('ix_confluence_sync_states_type_status', 'sync_type', 'status'),
    )


# Event listeners for automatic timestamp updates
@event.listens_for(ConfluenceWorkspace.updated_at, 'set')
def receive_workspace_updated_at(target, value, oldvalue, initiator):
    """Automatically update updated_at timestamp"""
    target.updated_at = datetime.utcnow()


@event.listens_for(ConfluenceSpace.updated_at, 'set')
def receive_space_updated_at(target, value, oldvalue, initiator):
    """Automatically update updated_at timestamp"""
    target.updated_at = datetime.utcnow()


@event.listens_for(ConfluencePage.updated_at, 'set')
def receive_page_updated_at(target, value, oldvalue, initiator):
    """Automatically update updated_at timestamp"""
    target.updated_at = datetime.utcnow()