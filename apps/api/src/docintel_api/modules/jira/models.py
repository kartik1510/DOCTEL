"""
Jira Database Models

Models for Jira workspaces, projects, boards, issues, comments, attachments, worklogs, and users.
All models support multi-tenancy with org_id and Row-Level Security (RLS).
"""

from datetime import datetime
from enum import Enum
from typing import Optional, List
from sqlalchemy import (
    Column, String, Text, DateTime, Boolean, Integer, 
    ForeignKey, JSON, Index, UniqueConstraint, CheckConstraint,
    event, Float
)
from sqlalchemy.orm import relationship, declarative_base
from sqlalchemy.dialects.postgresql import UUID, JSONB, ENUM as PGEnum
import uuid

from docintel_api.kernel.database import Base
from docintel_api.modules.rbac.models import AuditLog

# Enums
class JiraIssueType(str, Enum):
    """Jira issue types"""
    STORY = "story"
    BUG = "bug"
    TASK = "task"
    EPIC = "epic"
    SUB_TASK = "sub-task"
    IMPROVEMENT = "improvement"
    NEW_FEATURE = "new_feature"


class JiraPriority(str, Enum):
    """Jira priorities"""
    HIGHEST = "highest"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    LOWEST = "lowest"


class JiraStatus(str, Enum):
    """Jira issue statuses"""
    BACKLOG = "backlog"
    SELECTED_FOR_DEVELOPMENT = "selected_for_development"
    IN_PROGRESS = "in_progress"
    IN_REVIEW = "in_review"
    DONE = "done"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


class JiraBoardType(str, Enum):
    """Jira board types"""
    SCRUM = "scrum"
    KANBAN = "kanban"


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
class JiraWorkspace(Base):
    """
    Represents a connected Jira workspace (Jira Cloud instance).
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Jira workspace/site ID
        workspace_name: Jira workspace name
        workspace_url: Jira workspace URL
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
    __tablename__ = "jira_workspaces"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Jira workspace identifiers
    workspace_id = Column(String(50), unique=True, nullable=False, index=True)
    workspace_name = Column(String(255), nullable=False)
    workspace_url = Column(String(512))
    cloud_id = Column(String(100))  # Jira Cloud ID
    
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
    projects = relationship("JiraProject", back_populates="workspace", cascade="all, delete-orphan")
    users = relationship("JiraUser", back_populates="workspace", cascade="all, delete-orphan")
    sync_states = relationship("JiraSyncState", back_populates="workspace", cascade="all, delete-orphan")
    
    # Indexes
    __table_args__ = (
        Index('ix_jira_workspaces_org_active', 'org_id', 'is_active'),
        Index('ix_jira_workspaces_last_sync', 'last_sync_at'),
        CheckConstraint('sync_frequency > 0', name='check_sync_frequency_positive'),
    )


class JiraProject(Base):
    """
    Represents a Jira project.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Jira workspace
        project_id: Jira project ID
        project_key: Jira project key (e.g., "PROJ")
        project_name: Project name
        description: Project description
        project_type_key: Project type (software, business, etc.)
        lead_account_id: Project lead account ID
        lead_name: Project lead name
        url: Project URL
        is_selected: Whether project is selected for sync
        issue_count: Number of issues in project
        last_issue_sync_at: Last issue sync timestamp
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "jira_projects"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False)
    
    # Jira project identifiers
    project_id = Column(String(50), nullable=False)
    project_key = Column(String(20), nullable=False)
    project_name = Column(String(255), nullable=False)
    
    # Project metadata
    description = Column(Text)
    project_type_key = Column(String(50))
    url = Column(String(512))
    avatar_url = Column(String(512))
    
    # Project leadership
    lead_account_id = Column(String(50))
    lead_name = Column(String(255))
    lead_email = Column(String(255))
    
    # Synchronization state
    is_selected = Column(Boolean, default=False, nullable=False)
    issue_count = Column(Integer, default=0)
    last_issue_sync_at = Column(DateTime)
    sync_enabled = Column(Boolean, default=True)
    
    # Project settings
    insight = Column(JSONB)  # Additional project insights
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("JiraWorkspace", back_populates="projects")
    boards = relationship("JiraBoard", back_populates="project", cascade="all, delete-orphan")
    issues = relationship("JiraIssue", back_populates="project", cascade="all, delete-orphan")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'project_id', name='uq_jira_project_workspace'),
        UniqueConstraint('workspace_id', 'project_key', name='uq_jira_project_key'),
        Index('ix_jira_projects_org_selected', 'org_id', 'is_selected'),
        Index('ix_jira_projects_last_sync', 'last_issue_sync_at'),
    )


class JiraBoard(Base):
    """
    Represents a Jira board (Scrum or Kanban).
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Jira workspace
        project_id: Reference to Jira project
        board_id: Jira board ID
        board_name: Board name
        board_type: Board type (scrum/kanban)
        url: Board URL
        is_selected: Whether board is selected for sync
        column_config: Board column configuration
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "jira_boards"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False)
    project_id = Column(UUID(as_uuid=True), ForeignKey('jira_projects.id', ondelete='CASCADE'))
    
    # Jira board identifiers
    board_id = Column(String(50), nullable=False)
    board_name = Column(String(255), nullable=False)
    board_type = Column(PGEnum(JiraBoardType, name='jira_board_type'), nullable=False)
    
    # Board metadata
    url = Column(String(512))
    description = Column(Text)
    
    # Synchronization state
    is_selected = Column(Boolean, default=False, nullable=False)
    
    # Board configuration
    column_config = Column(JSONB)  # Column names and mappings
    filter_config = Column(JSONB)  # Board filter configuration
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("JiraWorkspace")
    project = relationship("JiraProject", back_populates="boards")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'board_id', name='uq_jira_board_workspace'),
        Index('ix_jira_boards_org_selected', 'org_id', 'is_selected'),
        Index('ix_jira_boards_project', 'project_id'),
    )


class JiraIssue(Base):
    """
    Represents a Jira issue.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Jira workspace
        project_id: Reference to Jira project
        board_id: Reference to Jira board
        issue_id: Jira issue ID
        issue_key: Jira issue key (e.g., "PROJ-123")
        summary: Issue summary/title
        description: Issue description
        issue_type: Issue type
        priority: Issue priority
        status: Issue status
        assignee_account_id: Assignee account ID
        assignee_name: Assignee name
        reporter_account_id: Reporter account ID
        reporter_name: Reporter name
        created_date: Issue creation date
        updated_date: Issue last update date
        due_date: Issue due date
        resolution_date: Issue resolution date
        story_points: Story points
        labels: Issue labels
        components: Issue components
        custom_fields: Custom fields
        attachments_count: Number of attachments
        comments_count: Number of comments
        worklogs_count: Number of worklogs
        parent_issue_id: Parent issue ID (for sub-tasks)
        parent_issue_key: Parent issue key
        document_id: Reference to processed document
        is_synced: Whether issue content is synced
        last_sync_at: Last sync timestamp
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "jira_issues"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False)
    project_id = Column(UUID(as_uuid=True), ForeignKey('jira_projects.id', ondelete='CASCADE'))
    board_id = Column(UUID(as_uuid=True), ForeignKey('jira_boards.id', ondelete='SET NULL'))
    
    # Jira issue identifiers
    issue_id = Column(String(50), nullable=False)
    issue_key = Column(String(50), nullable=False)
    summary = Column(Text, nullable=False)
    description = Column(Text)
    
    # Issue classification
    issue_type = Column(PGEnum(JiraIssueType, name='jira_issue_type'))
    priority = Column(PGEnum(JiraPriority, name='jira_priority'))
    status = Column(PGEnum(JiraStatus, name='jira_status'))
    
    # People
    assignee_account_id = Column(String(50))
    assignee_name = Column(String(255))
    assignee_email = Column(String(255))
    reporter_account_id = Column(String(50))
    reporter_name = Column(String(255))
    reporter_email = Column(String(255))
    
    # Dates
    created_date = Column(DateTime)
    updated_date = Column(DateTime)
    due_date = Column(DateTime)
    resolution_date = Column(DateTime)
    
    # Agile metrics
    story_points = Column(Float)
    original_estimate = Column(Float)  # in minutes
    remaining_estimate = Column(Float)  # in minutes
    time_spent = Column(Float)  # in minutes
    
    # Issue metadata
    labels = Column(JSONB)  # Array of labels
    components = Column(JSONB)  # Array of components
    custom_fields = Column(JSONB)  # Custom fields object
    environment = Column(Text)
    
    # Hierarchy
    parent_issue_id = Column(String(50))
    parent_issue_key = Column(String(50))
    epic_key = Column(String(50))
    epic_name = Column(String(255))
    sprint_name = Column(String(255))
    sprint_id = Column(String(50))
    
    # Counts
    attachments_count = Column(Integer, default=0)
    comments_count = Column(Integer, default=0)
    worklogs_count = Column(Integer, default=0)
    subtasks_count = Column(Integer, default=0)
    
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
    workspace = relationship("JiraWorkspace")
    project = relationship("JiraProject", back_populates="issues")
    board = relationship("JiraBoard")
    comments = relationship("JiraComment", back_populates="issue", cascade="all, delete-orphan")
    attachments = relationship("JiraAttachment", back_populates="issue", cascade="all, delete-orphan")
    worklogs = relationship("JiraWorklog", back_populates="issue", cascade="all, delete-orphan")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'issue_id', name='uq_jira_issue_workspace'),
        UniqueConstraint('workspace_id', 'issue_key', name='uq_jira_issue_key'),
        Index('ix_jira_issues_org_project', 'org_id', 'project_id'),
        Index('ix_jira_issues_status', 'status'),
        Index('ix_jira_issues_type', 'issue_type'),
        Index('ix_jira_issues_assignee', 'assignee_account_id'),
        Index('ix_jira_issues_updated', 'updated_date'),
        Index('ix_jira_issues_created', 'created_date'),
        Index('ix_jira_issues_synced', 'is_synced'),
    )


class JiraComment(Base):
    """
    Represents a Jira issue comment.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Jira workspace
        issue_id: Reference to Jira issue
        comment_id: Jira comment ID
        body: Comment body/text
        author_account_id: Comment author account ID
        author_name: Comment author name
        created_date: Comment creation date
        updated_date: Comment last update date
        is_internal: Whether comment is internal
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "jira_comments"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False)
    issue_id = Column(UUID(as_uuid=True), ForeignKey('jira_issues.id', ondelete='CASCADE'), nullable=False)
    
    # Jira comment identifiers
    comment_id = Column(String(50), nullable=False)
    body = Column(Text, nullable=False)
    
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
    search_vector = Column(String)  # For full-text search
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("JiraWorkspace")
    issue = relationship("JiraIssue", back_populates="comments")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'comment_id', name='uq_jira_comment_workspace'),
        UniqueConstraint('issue_id', 'comment_id', name='uq_jira_comment_issue'),
        Index('ix_jira_comments_issue', 'issue_id'),
        Index('ix_jira_comments_author', 'author_account_id'),
        Index('ix_jira_comments_created', 'created_date'),
    )


class JiraAttachment(Base):
    """
    Represents a Jira issue attachment.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Jira workspace
        issue_id: Reference to Jira issue
        attachment_id: Jira attachment ID
        filename: Attachment filename
        content_type: MIME content type
        size: Attachment size in bytes
        url: Attachment URL
        author_account_id: Uploader account ID
        author_name: Uploader name
        created_date: Upload date
        document_id: Reference to processed document
        is_processed: Whether attachment is processed
        download_url: Temporary download URL
        thumbnail_url: Thumbnail URL
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "jira_attachments"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False)
    issue_id = Column(UUID(as_uuid=True), ForeignKey('jira_issues.id', ondelete='CASCADE'), nullable=False)
    
    # Jira attachment identifiers
    attachment_id = Column(String(50), nullable=False)
    filename = Column(String(512), nullable=False)
    content_type = Column(String(100))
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
    workspace = relationship("JiraWorkspace")
    issue = relationship("JiraIssue", back_populates="attachments")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'attachment_id', name='uq_jira_attachment_workspace'),
        UniqueConstraint('issue_id', 'attachment_id', name='uq_jira_attachment_issue'),
        Index('ix_jira_attachments_issue', 'issue_id'),
        Index('ix_jira_attachments_processed', 'is_processed'),
        Index('ix_jira_attachments_document', 'document_id'),
    )


class JiraWorklog(Base):
    """
    Represents a Jira issue worklog entry.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Jira workspace
        issue_id: Reference to Jira issue
        worklog_id: Jira worklog ID
        time_spent: Time spent in minutes
        time_spent_seconds: Time spent in seconds
        started_date: Work start date
        author_account_id: Worker account ID
        author_name: Worker name
        created_date: Worklog creation date
        updated_date: Worklog last update date
        comment: Worklog comment
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "jira_worklogs"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False)
    issue_id = Column(UUID(as_uuid=True), ForeignKey('jira_issues.id', ondelete='CASCADE'), nullable=False)
    
    # Jira worklog identifiers
    worklog_id = Column(String(50), nullable=False)
    time_spent = Column(String(50))  # Human-readable (e.g., "2h 30m")
    time_spent_seconds = Column(Integer)  # in seconds
    
    # Work period
    started_date = Column(DateTime, nullable=False)
    
    # Worker
    author_account_id = Column(String(50), nullable=False)
    author_name = Column(String(255), nullable=False)
    author_email = Column(String(255))
    
    # Worklog content
    comment = Column(Text)
    
    # Dates
    created_date = Column(DateTime, nullable=False)
    updated_date = Column(DateTime)
    
    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Relationships
    workspace = relationship("JiraWorkspace")
    issue = relationship("JiraIssue", back_populates="worklogs")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'worklog_id', name='uq_jira_worklog_workspace'),
        UniqueConstraint('issue_id', 'worklog_id', name='uq_jira_worklog_issue'),
        Index('ix_jira_worklogs_issue', 'issue_id'),
        Index('ix_jira_worklogs_author', 'author_account_id'),
        Index('ix_jira_worklogs_started', 'started_date'),
    )


class JiraUser(Base):
    """
    Represents a Jira user.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Jira workspace
        account_id: Jira account ID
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
    __tablename__ = "jira_users"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False)
    
    # Jira user identifiers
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
    workspace = relationship("JiraWorkspace", back_populates="users")
    
    # Indexes and constraints
    __table_args__ = (
        UniqueConstraint('workspace_id', 'account_id', name='uq_jira_user_workspace'),
        Index('ix_jira_users_email', 'email'),
        Index('ix_jira_users_internal', 'internal_user_id'),
        CheckConstraint('email IS NULL OR email LIKE \'%@%\'', name='check_jira_user_email_format'),
    )


class JiraSyncState(Base):
    """
    Represents synchronization state for Jira workspaces.
    
    Attributes:
        id: Primary key
        org_id: Organization ID (multi-tenancy)
        workspace_id: Reference to Jira workspace
        sync_type: Type of synchronization
        status: Synchronization status
        started_at: Sync start time
        completed_at: Sync completion time
        projects_synced: Number of projects synced
        boards_synced: Number of boards synced
        issues_synced: Number of issues synced
        comments_synced: Number of comments synced
        attachments_synced: Number of attachments synced
        worklogs_synced: Number of worklogs synced
        errors_count: Number of errors encountered
        last_cursor: Last cursor position for incremental sync
        error_message: Error message if failed
        metadata: Additional sync metadata
        created_at: Creation timestamp
        updated_at: Last update timestamp
    """
    __tablename__ = "jira_sync_states"
    
    # Primary key
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Multi-tenancy
    org_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # Foreign keys
    workspace_id = Column(UUID(as_uuid=True), ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False)
    
    # Sync configuration
    sync_type = Column(PGEnum(SyncType, name='jira_sync_type'), nullable=False)
    status = Column(PGEnum(SyncStatus, name='jira_sync_status'), nullable=False)
    
    # Timestamps
    started_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime)
    estimated_completion = Column(DateTime)
    
    # Sync statistics
    projects_synced = Column(Integer, default=0)
    boards_synced = Column(Integer, default=0)
    issues_synced = Column(Integer, default=0)
    comments_synced = Column(Integer, default=0)
    attachments_synced = Column(Integer, default=0)
    worklogs_synced = Column(Integer, default=0)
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
    workspace = relationship("JiraWorkspace", back_populates="sync_states")
    
    # Indexes and constraints
    __table_args__ = (
        Index('ix_jira_sync_states_workspace', 'workspace_id'),
        Index('ix_jira_sync_states_status', 'status'),
        Index('ix_jira_sync_states_started', 'started_at'),
        Index('ix_jira_sync_states_type_status', 'sync_type', 'status'),
    )


# Event listeners for automatic timestamp updates
@event.listens_for(JiraWorkspace.updated_at, 'set')
def receive_workspace_updated_at(target, value, oldvalue, initiator):
    """Automatically update updated_at timestamp"""
    target.updated_at = datetime.utcnow()


@event.listens_for(JiraProject.updated_at, 'set')
def receive_project_updated_at(target, value, oldvalue, initiator):
    """Automatically update updated_at timestamp"""
    target.updated_at = datetime.utcnow()


@event.listens_for(JiraIssue.updated_at, 'set')
def receive_issue_updated_at(target, value, oldvalue, initiator):
    """Automatically update updated_at timestamp"""
    target.updated_at = datetime.utcnow()