"""
Jira Pydantic Schemas

Request and response schemas for Jira operations including OAuth,
synchronization, MCP tools, and AI agent integration.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any, Literal
from uuid import UUID
from pydantic import BaseModel, Field, HttpUrl, EmailStr, validator
from enum import Enum


# Enums
class JiraIssueTypeSchema(str, Enum):
    """Jira issue types"""
    STORY = "story"
    BUG = "bug"
    TASK = "task"
    EPIC = "epic"
    SUB_TASK = "sub-task"
    IMPROVEMENT = "improvement"
    NEW_FEATURE = "new_feature"


class JiraPrioritySchema(str, Enum):
    """Jira priorities"""
    HIGHEST = "highest"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    LOWEST = "lowest"


class JiraStatusSchema(str, Enum):
    """Jira issue statuses"""
    BACKLOG = "backlog"
    SELECTED_FOR_DEVELOPMENT = "selected_for_development"
    IN_PROGRESS = "in_progress"
    IN_REVIEW = "in_review"
    DONE = "done"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


class JiraBoardTypeSchema(str, Enum):
    """Jira board types"""
    SCRUM = "scrum"
    KANBAN = "kanban"


class SyncStatusSchema(str, Enum):
    """Synchronization status"""
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    PARTIAL = "partial"
    PAUSED = "paused"


class SyncTypeSchema(str, Enum):
    """Synchronization types"""
    INITIAL = "initial"
    INCREMENTAL = "incremental"
    REALTIME = "realtime"


# ============================================================================
# OAuth Schemas
# ============================================================================

class JiraOAuthInitRequest(BaseModel):
    """Request to initialize Jira OAuth flow"""
    redirect_uri: str = Field(..., description="OAuth redirect URI")
    state: Optional[str] = Field(None, description="Optional state parameter")


class JiraOAuthInitResponse(BaseModel):
    """Response with OAuth authorization URL"""
    authorization_url: str = Field(..., description="OAuth authorization URL")
    state: str = Field(..., description="State parameter for CSRF protection")
    expires_at: datetime = Field(..., description="State expiration time")


class JiraOAuthCallbackRequest(BaseModel):
    """OAuth callback request"""
    code: str = Field(..., description="OAuth authorization code")
    state: str = Field(..., description="State parameter from init")


class JiraOAuthTokenResponse(BaseModel):
    """OAuth token response"""
    access_token: str = Field(..., description="Encrypted access token")
    refresh_token: str = Field(..., description="Encrypted refresh token")
    expires_at: datetime = Field(..., description="Token expiration time")
    scopes: List[str] = Field(default_factory=list, description="Granted scopes")


class JiraTokenRefreshRequest(BaseModel):
    """Token refresh request"""
    workspace_id: UUID = Field(..., description="Workspace ID")


class JiraTokenRefreshResponse(BaseModel):
    """Token refresh response"""
    access_token: str = Field(..., description="New encrypted access token")
    expires_at: datetime = Field(..., description="New token expiration time")


# ============================================================================
# Workspace Schemas
# ============================================================================

class JiraWorkspaceResponse(BaseModel):
    """Jira workspace response"""
    id: UUID = Field(..., description="Workspace ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: str = Field(..., description="Jira workspace ID")
    workspace_name: str = Field(..., description="Workspace name")
    workspace_url: Optional[str] = Field(None, description="Workspace URL")
    cloud_id: Optional[str] = Field(None, description="Jira Cloud ID")
    avatar_url: Optional[str] = Field(None, description="Avatar URL")
    timezone: Optional[str] = Field(None, description="Workspace timezone")
    is_active: bool = Field(..., description="Whether workspace is active")
    connection_status: str = Field(..., description="Connection status")
    last_sync_at: Optional[datetime] = Field(None, description="Last sync time")
    last_sync_status: Optional[str] = Field(None, description="Last sync status")
    sync_frequency: int = Field(..., description="Sync frequency in hours")
    sync_enabled: bool = Field(..., description="Whether sync is enabled")
    error_message: Optional[str] = Field(None, description="Last error message")
    created_at: datetime = Field(..., description="Creation time")
    updated_at: datetime = Field(..., description="Last update time")
    
    class Config:
        from_attributes = True


class JiraWorkspaceUpdateRequest(BaseModel):
    """Workspace update request"""
    sync_frequency: Optional[int] = Field(None, ge=1, le=168, description="Sync frequency in hours (1-168)")
    sync_enabled: Optional[bool] = Field(None, description="Enable/disable sync")
    is_active: Optional[bool] = Field(None, description="Activate/deactivate workspace")


class JiraWorkspaceDisconnectRequest(BaseModel):
    """Workspace disconnect request"""
    confirm: bool = Field(..., description="Confirm disconnection")


# ============================================================================
# Project Schemas
# ============================================================================

class JiraProjectResponse(BaseModel):
    """Jira project response"""
    id: UUID = Field(..., description="Project ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    project_id: str = Field(..., description="Jira project ID")
    project_key: str = Field(..., description="Project key")
    project_name: str = Field(..., description="Project name")
    description: Optional[str] = Field(None, description="Project description")
    project_type_key: Optional[str] = Field(None, description="Project type")
    url: Optional[str] = Field(None, description="Project URL")
    avatar_url: Optional[str] = Field(None, description="Avatar URL")
    lead_name: Optional[str] = Field(None, description="Project lead name")
    lead_email: Optional[str] = Field(None, description="Project lead email")
    is_selected: bool = Field(..., description="Whether selected for sync")
    issue_count: int = Field(..., description="Number of issues")
    last_issue_sync_at: Optional[datetime] = Field(None, description="Last issue sync time")
    sync_enabled: bool = Field(..., description="Whether sync is enabled")
    created_at: datetime = Field(..., description="Creation time")
    updated_at: datetime = Field(..., description="Last update time")
    
    class Config:
        from_attributes = True


class JiraProjectSelectRequest(BaseModel):
    """Project selection request"""
    project_ids: List[UUID] = Field(..., description="Project IDs to select")


# ============================================================================
# Board Schemas
# ============================================================================

class JiraBoardResponse(BaseModel):
    """Jira board response"""
    id: UUID = Field(..., description="Board ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    project_id: Optional[UUID] = Field(None, description="Project ID")
    board_id: str = Field(..., description="Jira board ID")
    board_name: str = Field(..., description="Board name")
    board_type: JiraBoardTypeSchema = Field(..., description="Board type")
    url: Optional[str] = Field(None, description="Board URL")
    description: Optional[str] = Field(None, description="Board description")
    is_selected: bool = Field(..., description="Whether selected for sync")
    column_config: Optional[Dict[str, Any]] = Field(None, description="Column configuration")
    created_at: datetime = Field(..., description="Creation time")
    updated_at: datetime = Field(..., description="Last update time")
    
    class Config:
        from_attributes = True


# ============================================================================
# Issue Schemas
# ============================================================================

class JiraIssueResponse(BaseModel):
    """Jira issue response"""
    id: UUID = Field(..., description="Issue ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    project_id: Optional[UUID] = Field(None, description="Project ID")
    board_id: Optional[UUID] = Field(None, description="Board ID")
    issue_id: str = Field(..., description="Jira issue ID")
    issue_key: str = Field(..., description="Issue key")
    summary: str = Field(..., description="Issue summary")
    description: Optional[str] = Field(None, description="Issue description")
    issue_type: Optional[JiraIssueTypeSchema] = Field(None, description="Issue type")
    priority: Optional[JiraPrioritySchema] = Field(None, description="Issue priority")
    status: Optional[JiraStatusSchema] = Field(None, description="Issue status")
    assignee_name: Optional[str] = Field(None, description="Assignee name")
    assignee_email: Optional[str] = Field(None, description="Assignee email")
    reporter_name: Optional[str] = Field(None, description="Reporter name")
    reporter_email: Optional[str] = Field(None, description="Reporter email")
    created_date: Optional[datetime] = Field(None, description="Creation date")
    updated_date: Optional[datetime] = Field(None, description="Last update date")
    due_date: Optional[datetime] = Field(None, description="Due date")
    resolution_date: Optional[datetime] = Field(None, description="Resolution date")
    story_points: Optional[float] = Field(None, description="Story points")
    labels: List[str] = Field(default_factory=list, description="Issue labels")
    components: List[str] = Field(default_factory=list, description="Issue components")
    custom_fields: Dict[str, Any] = Field(default_factory=dict, description="Custom fields")
    parent_issue_key: Optional[str] = Field(None, description="Parent issue key")
    epic_key: Optional[str] = Field(None, description="Epic key")
    epic_name: Optional[str] = Field(None, description="Epic name")
    sprint_name: Optional[str] = Field(None, description="Sprint name")
    attachments_count: int = Field(..., description="Number of attachments")
    comments_count: int = Field(..., description="Number of comments")
    worklogs_count: int = Field(..., description="Number of worklogs")
    subtasks_count: int = Field(..., description="Number of subtasks")
    is_synced: bool = Field(..., description="Whether content is synced")
    last_sync_at: Optional[datetime] = Field(None, description="Last sync time")
    created_at: datetime = Field(..., description="Creation time")
    updated_at: datetime = Field(..., description="Last update time")
    
    class Config:
        from_attributes = True


class JiraSearchIssuesRequest(BaseModel):
    """Search issues request"""
    query: Optional[str] = Field(None, description="Search query (JQL)")
    project_keys: Optional[List[str]] = Field(None, description="Filter by project keys")
    issue_types: Optional[List[JiraIssueTypeSchema]] = Field(None, description="Filter by issue types")
    statuses: Optional[List[JiraStatusSchema]] = Field(None, description="Filter by statuses")
    priorities: Optional[List[JiraPrioritySchema]] = Field(None, description="Filter by priorities")
    assignees: Optional[List[str]] = Field(None, description="Filter by assignee account IDs")
    labels: Optional[List[str]] = Field(None, description="Filter by labels")
    created_after: Optional[datetime] = Field(None, description="Filter by creation date")
    updated_after: Optional[datetime] = Field(None, description="Filter by update date")
    limit: int = Field(50, ge=1, le=100, description="Maximum results")
    offset: int = Field(0, ge=0, description="Pagination offset")
    include_comments: bool = Field(False, description="Include comments")
    include_attachments: bool = Field(False, description="Include attachments metadata")


class JiraSearchIssuesResponse(BaseModel):
    """Search issues response"""
    total: int = Field(..., description="Total matching issues")
    issues: List[JiraIssueResponse] = Field(..., description="Matching issues")
    limit: int = Field(..., description="Results limit")
    offset: int = Field(..., description="Results offset")


# ============================================================================
# Comment Schemas
# ============================================================================

class JiraCommentResponse(BaseModel):
    """Jira comment response"""
    id: UUID = Field(..., description="Comment ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    issue_id: UUID = Field(..., description="Issue ID")
    comment_id: str = Field(..., description="Jira comment ID")
    body: str = Field(..., description="Comment body")
    author_name: str = Field(..., description="Author name")
    author_email: Optional[str] = Field(None, description="Author email")
    created_date: datetime = Field(..., description="Creation date")
    updated_date: Optional[datetime] = Field(None, description="Last update date")
    is_internal: bool = Field(..., description="Whether internal comment")
    created_at: datetime = Field(..., description="Creation time")
    updated_at: datetime = Field(..., description="Last update time")
    
    class Config:
        from_attributes = True


# ============================================================================
# Attachment Schemas
# ============================================================================

class JiraAttachmentResponse(BaseModel):
    """Jira attachment response"""
    id: UUID = Field(..., description="Attachment ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    issue_id: UUID = Field(..., description="Issue ID")
    attachment_id: str = Field(..., description="Jira attachment ID")
    filename: str = Field(..., description="Filename")
    content_type: Optional[str] = Field(None, description="MIME type")
    size: Optional[int] = Field(None, description="Size in bytes")
    url: str = Field(..., description="Attachment URL")
    download_url: Optional[str] = Field(None, description="Download URL")
    thumbnail_url: Optional[str] = Field(None, description="Thumbnail URL")
    author_name: str = Field(..., description="Uploader name")
    author_email: Optional[str] = Field(None, description="Uploader email")
    created_date: datetime = Field(..., description="Upload date")
    document_id: Optional[UUID] = Field(None, description="Processed document ID")
    is_processed: bool = Field(..., description="Whether processed")
    processing_status: Optional[str] = Field(None, description="Processing status")
    created_at: datetime = Field(..., description="Creation time")
    updated_at: datetime = Field(..., description="Last update time")
    
    class Config:
        from_attributes = True


# ============================================================================
# Worklog Schemas
# ============================================================================

class JiraWorklogResponse(BaseModel):
    """Jira worklog response"""
    id: UUID = Field(..., description="Worklog ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    issue_id: UUID = Field(..., description="Issue ID")
    worklog_id: str = Field(..., description="Jira worklog ID")
    time_spent: Optional[str] = Field(None, description="Human-readable time spent")
    time_spent_seconds: Optional[int] = Field(None, description="Time spent in seconds")
    started_date: datetime = Field(..., description="Work start date")
    author_name: str = Field(..., description="Worker name")
    author_email: Optional[str] = Field(None, description="Worker email")
    comment: Optional[str] = Field(None, description="Worklog comment")
    created_date: datetime = Field(..., description="Creation date")
    updated_date: Optional[datetime] = Field(None, description="Last update date")
    created_at: datetime = Field(..., description="Creation time")
    updated_at: datetime = Field(..., description="Last update time")
    
    class Config:
        from_attributes = True


# ============================================================================
# Sync Schemas
# ============================================================================

class JiraSyncInitRequest(BaseModel):
    """Sync initialization request"""
    sync_type: SyncTypeSchema = Field(..., description="Type of sync")
    project_ids: Optional[List[UUID]] = Field(None, description="Specific projects to sync")
    full_refresh: bool = Field(False, description="Force full refresh")


class JiraSyncStatusResponse(BaseModel):
    """Sync status response"""
    id: UUID = Field(..., description="Sync ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    sync_type: SyncTypeSchema = Field(..., description="Type of sync")
    status: SyncStatusSchema = Field(..., description="Sync status")
    started_at: datetime = Field(..., description="Start time")
    completed_at: Optional[datetime] = Field(None, description="Completion time")
    estimated_completion: Optional[datetime] = Field(None, description="Estimated completion")
    projects_synced: int = Field(..., description="Projects synced")
    boards_synced: int = Field(..., description="Boards synced")
    issues_synced: int = Field(..., description="Issues synced")
    comments_synced: int = Field(..., description="Comments synced")
    attachments_synced: int = Field(..., description="Attachments synced")
    worklogs_synced: int = Field(..., description="Worklogs synced")
    users_synced: int = Field(..., description="Users synced")
    total_items: Optional[int] = Field(None, description="Total items to sync")
    processed_items: int = Field(..., description="Items processed")
    progress_percentage: int = Field(..., description="Progress percentage")
    errors_count: int = Field(..., description="Errors encountered")
    error_message: Optional[str] = Field(None, description="Error message")
    retry_count: int = Field(..., description="Retry count")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Additional metadata")
    created_at: datetime = Field(..., description="Creation time")
    updated_at: datetime = Field(..., description="Last update time")
    
    class Config:
        from_attributes = True


# ============================================================================
# Metrics Schemas
# ============================================================================

class JiraMetricsResponse(BaseModel):
    """Jira connector metrics"""
    # Workspace metrics
    total_workspaces: int = Field(..., description="Total connected workspaces")
    active_workspaces: int = Field(..., description="Active workspaces")
    
    # Project metrics
    total_projects: int = Field(..., description="Total projects discovered")
    selected_projects: int = Field(..., description="Projects selected for sync")
    
    # Board metrics
    total_boards: int = Field(..., description="Total boards discovered")
    selected_boards: int = Field(..., description="Boards selected for sync")
    
    # Issue metrics
    total_issues: int = Field(..., description="Total issues synchronized")
    synced_issues: int = Field(..., description="Issues synced to knowledge base")
    
    # Content metrics
    total_comments: int = Field(..., description="Total comments synchronized")
    total_attachments: int = Field(..., description="Total attachments synchronized")
    processed_attachments: int = Field(..., description="Attachments processed")
    total_worklogs: int = Field(..., description="Total worklogs synchronized")
    total_users: int = Field(..., description="Total users discovered")
    
    # Sync metrics
    active_syncs: int = Field(..., description="Active sync operations")
    successful_syncs: int = Field(..., description="Successful syncs")
    failed_syncs: int = Field(..., description="Failed syncs")
    avg_sync_duration: Optional[float] = Field(None, description="Average sync duration in seconds")
    
    # Storage metrics
    storage_used: Optional[int] = Field(None, description="Storage used in bytes")
    
    # Timestamp
    generated_at: datetime = Field(..., description="Metrics generation time")


class JiraWorkspaceMetricsResponse(BaseModel):
    """Jira workspace-specific metrics"""
    workspace_id: UUID = Field(..., description="Workspace ID")
    workspace_name: str = Field(..., description="Workspace name")
    
    # Project metrics
    total_projects: int = Field(..., description="Total projects")
    selected_projects: int = Field(..., description="Selected projects")
    
    # Board metrics
    total_boards: int = Field(..., description="Total boards")
    selected_boards: int = Field(..., description="Selected boards")
    
    # Issue metrics
    total_issues: int = Field(..., description="Total issues")
    synced_issues: int = Field(..., description="Synced issues")
    
    # Content metrics
    total_comments: int = Field(..., description="Total comments")
    total_attachments: int = Field(..., description="Total attachments")
    processed_attachments: int = Field(..., description="Processed attachments")
    total_worklogs: int = Field(..., description="Total worklogs")
    
    # Sync metrics
    last_sync_at: Optional[datetime] = Field(None, description="Last sync time")
    last_sync_status: Optional[str] = Field(None, description="Last sync status")
    total_syncs: int = Field(..., description="Total sync operations")
    successful_syncs: int = Field(..., description="Successful syncs")
    
    # Timestamp
    generated_at: datetime = Field(..., description="Metrics generation time")


# ============================================================================
# MCP Tool Schemas
# ============================================================================

class JiraMCPSearchIssuesRequest(BaseModel):
    """MCP search issues request"""
    query: str = Field(..., description="Search query")
    project_keys: Optional[List[str]] = Field(None, description="Filter by projects")
    issue_types: Optional[List[str]] = Field(None, description="Filter by issue types")
    statuses: Optional[List[str]] = Field(None, description="Filter by statuses")
    limit: int = Field(10, ge=1, le=50, description="Maximum results")


class JiraMCPReadIssueRequest(BaseModel):
    """MCP read issue request"""
    issue_key: str = Field(..., description="Issue key")
    include_comments: bool = Field(True, description="Include comments")
    include_attachments: bool = Field(False, description="Include attachments metadata")
    include_worklogs: bool = Field(False, description="Include worklogs")


class JiraMCPReadCommentsRequest(BaseModel):
    """MCP read comments request"""
    issue_key: str = Field(..., description="Issue key")
    limit: int = Field(50, ge=1, le=100, description="Maximum comments")


class JiraMCPSearchProjectsRequest(BaseModel):
    """MCP search projects request"""
    query: Optional[str] = Field(None, description="Search query")
    limit: int = Field(20, ge=1, le=50, description="Maximum results")


class JiraMCPListBoardsRequest(BaseModel):
    """MCP list boards request"""
    project_key: Optional[str] = Field(None, description="Filter by project key")
    board_type: Optional[str] = Field(None, description="Filter by board type")
    limit: int = Field(20, ge=1, le=50, description="Maximum results")


class JiraMCPDownloadAttachmentRequest(BaseModel):
    """MCP download attachment request"""
    attachment_id: str = Field(..., description="Attachment ID")


# ============================================================================
# AI Agent Integration Schemas
# ============================================================================

class JiraKnowledgeQueryRequest(BaseModel):
    """Knowledge query request for AI agents"""
    query: str = Field(..., description="Natural language query")
    project_keys: Optional[List[str]] = Field(None, description="Filter by projects")
    issue_types: Optional[List[str]] = Field(None, description="Filter by issue types")
    time_range: Optional[str] = Field(None, description="Time range filter")
    limit: int = Field(10, ge=1, le=20, description="Maximum results")
    include_citations: bool = Field(True, description="Include citations")


class JiraKnowledgeResponse(BaseModel):
    """Knowledge response for AI agents"""
    query: str = Field(..., description="Original query")
    results: List[JiraIssueResponse] = Field(..., description="Matching issues")
    total_results: int = Field(..., description="Total matching issues")
    citations: Optional[List[Dict[str, Any]]] = Field(None, description="Citation data")
    context: Optional[str] = Field(None, description="Relevant context excerpt")


class JiraIssueCitationRequest(BaseModel):
    """Issue citation request"""
    issue_key: str = Field(..., description="Issue key")
    format: str = Field("markdown", description="Citation format")


class JiraIssueCitationResponse(BaseModel):
    """Issue citation response"""
    issue_key: str = Field(..., description="Issue key")
    citation: str = Field(..., description="Formatted citation")
    metadata: Dict[str, Any] = Field(..., description="Citation metadata")


# ============================================================================
# Webhook Schemas
# ============================================================================

class JiraWebhookEvent(BaseModel):
    """Jira webhook event"""
    webhook_id: str = Field(..., description="Webhook ID")
    timestamp: datetime = Field(..., description="Event timestamp")
    event_type: str = Field(..., description="Event type")
    issue_id: Optional[str] = Field(None, description="Related issue ID")
    issue_key: Optional[str] = Field(None, description="Related issue key")
    project_id: Optional[str] = Field(None, description="Related project ID")
    user_id: Optional[str] = Field(None, description="User who triggered event")
    changes: Optional[Dict[str, Any]] = Field(None, description="Event changes")


class JiraWebhookVerification(BaseModel):
    """Webhook verification request"""
    verification_token: str = Field(..., description="Verification token")