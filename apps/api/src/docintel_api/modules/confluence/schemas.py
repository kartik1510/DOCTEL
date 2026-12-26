"""
Confluence MCP Schemas

Request and response schemas for Confluence operations including OAuth,
synchronization, MCP tools, and AI agent integration.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any
from uuid import UUID
from pydantic import BaseModel, Field, HttpUrl
from enum import Enum


# Enums
class ConfluenceSpaceTypeSchema(str, Enum):
    """Confluence space types"""
    GLOBAL = "global"
    PERSONAL = "personal"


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

class ConfluenceOAuthInitRequest(BaseModel):
    """Request to initialize Confluence OAuth flow"""
    redirect_uri: str = Field(..., description="OAuth redirect URI")
    state: Optional[str] = Field(None, description="Optional state parameter")


class ConfluenceOAuthInitResponse(BaseModel):
    """Response with OAuth authorization URL"""
    authorization_url: str = Field(..., description="OAuth authorization URL")
    state: str = Field(..., description="State parameter for CSRF protection")
    expires_at: datetime = Field(..., description="State expiration time")


class ConfluenceOAuthCallbackRequest(BaseModel):
    """OAuth callback request"""
    code: str = Field(..., description="OAuth authorization code")
    state: str = Field(..., description="State parameter from init")


class ConfluenceOAuthTokenResponse(BaseModel):
    """OAuth token response"""
    access_token: str = Field(..., description="Encrypted access token")
    refresh_token: str = Field(..., description="Encrypted refresh token")
    expires_at: datetime = Field(..., description="Token expiration time")
    scopes: List[str] = Field(default_factory=list, description="Granted scopes")


# ============================================================================
# Workspace Schemas
# ============================================================================

class ConfluenceWorkspaceResponse(BaseModel):
    """Confluence workspace response"""
    id: UUID = Field(..., description="Workspace ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: str = Field(..., description="Confluence workspace ID")
    workspace_name: str = Field(..., description="Workspace name")
    workspace_url: Optional[str] = Field(None, description="Workspace URL")
    cloud_id: Optional[str] = Field(None, description="Confluence Cloud ID")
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


class ConfluenceWorkspaceUpdateRequest(BaseModel):
    """Workspace update request"""
    sync_frequency: Optional[int] = Field(None, ge=1, le=168, description="Sync frequency in hours")
    sync_enabled: Optional[bool] = Field(None, description="Enable/disable sync")
    is_active: Optional[bool] = Field(None, description="Activate/deactivate workspace")


# ============================================================================
# Space Schemas
# ============================================================================

class ConfluenceSpaceResponse(BaseModel):
    """Confluence space response"""
    id: UUID = Field(..., description="Space ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    space_id: str = Field(..., description="Confluence space ID")
    space_key: str = Field(..., description="Space key")
    space_name: str = Field(..., description="Space name")
    description: Optional[str] = Field(None, description="Space description")
    space_type: Optional[ConfluenceSpaceTypeSchema] = Field(None, description="Space type")
    homepage_id: Optional[str] = Field(None, description="Homepage page ID")
    url: Optional[str] = Field(None, description="Space URL")
    avatar_url: Optional[str] = Field(None, description="Avatar URL")
    is_selected: bool = Field(..., description="Whether selected for sync")
    pages_count: int = Field(..., description="Number of pages")
    blog_posts_count: int = Field(..., description="Number of blog posts")
    last_page_sync_at: Optional[datetime] = Field(None, description="Last page sync time")
    sync_enabled: bool = Field(..., description="Whether sync is enabled")
    created_at: datetime = Field(..., description="Creation time")
    updated_at: datetime = Field(..., description="Last update time")
    
    class Config:
        from_attributes = True


# ============================================================================
# Page Schemas
# ============================================================================

class ConfluencePageResponse(BaseModel):
    """Confluence page response"""
    id: UUID = Field(..., description="Page ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    space_id: Optional[UUID] = Field(None, description="Space ID")
    page_id: str = Field(..., description="Confluence page ID")
    page_title: str = Field(..., description="Page title")
    content: Optional[str] = Field(None, description="Page content")
    content_format: Optional[str] = Field(None, description="Content format")
    status: str = Field(..., description="Page status")
    parent_page_id: Optional[str] = Field(None, description="Parent page ID")
    parent_page_title: Optional[str] = Field(None, description="Parent page title")
    author_name: str = Field(..., description="Author name")
    author_email: Optional[str] = Field(None, description="Author email")
    created_date: datetime = Field(..., description="Creation date")
    updated_date: datetime = Field(..., description="Last update date")
    version: int = Field(..., description="Page version")
    labels: List[str] = Field(default_factory=list, description="Page labels")
    attachments_count: int = Field(..., description="Number of attachments")
    comments_count: int = Field(..., description="Number of comments")
    child_pages_count: int = Field(..., description="Number of child pages")
    is_synced: bool = Field(..., description="Whether content is synced")
    last_sync_at: Optional[datetime] = Field(None, description="Last sync time")
    created_at: datetime = Field(..., description="Creation time")
    updated_at: datetime = Field(..., description="Last update time")
    
    class Config:
        from_attributes = True


class ConfluenceSearchPagesRequest(BaseModel):
    """Search pages request"""
    query: Optional[str] = Field(None, description="Search query (CQL)")
    space_keys: Optional[List[str]] = Field(None, description="Filter by space keys")
    labels: Optional[List[str]] = Field(None, description="Filter by labels")
    created_after: Optional[datetime] = Field(None, description="Filter by creation date")
    updated_after: Optional[datetime] = Field(None, description="Filter by update date")
    limit: int = Field(50, ge=1, le=100, description="Maximum results")
    offset: int = Field(0, ge=0, description="Pagination offset")
    include_comments: bool = Field(False, description="Include comments")
    include_attachments: bool = Field(False, description="Include attachments metadata")


class ConfluenceSearchPagesResponse(BaseModel):
    """Search pages response"""
    total: int = Field(..., description="Total matching pages")
    pages: List[ConfluencePageResponse] = Field(..., description="Matching pages")
    limit: int = Field(..., description="Results limit")
    offset: int = Field(..., description="Results offset")


# ============================================================================
# Blog Post Schemas
# ============================================================================

class ConfluenceBlogPostResponse(BaseModel):
    """Confluence blog post response"""
    id: UUID = Field(..., description="Blog post ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    space_id: Optional[UUID] = Field(None, description="Space ID")
    blog_id: str = Field(..., description="Confluence blog ID")
    blog_title: str = Field(..., description="Blog post title")
    content: Optional[str] = Field(None, description="Blog post content")
    content_format: Optional[str] = Field(None, description="Content format")
    author_name: str = Field(..., description="Author name")
    author_email: Optional[str] = Field(None, description="Author email")
    created_date: datetime = Field(..., description="Creation date")
    updated_date: datetime = Field(..., description="Last update date")
    version: int = Field(..., description="Version number")
    labels: List[str] = Field(default_factory=list, description="Labels")
    attachments_count: int = Field(..., description="Number of attachments")
    comments_count: int = Field(..., description="Number of comments")
    is_synced: bool = Field(..., description="Whether content is synced")
    created_at: datetime = Field(..., description="Creation time")
    updated_at: datetime = Field(..., description="Last update time")
    
    class Config:
        from_attributes = True


# ============================================================================
# Comment Schemas
# ============================================================================

class ConfluenceCommentResponse(BaseModel):
    """Confluence comment response"""
    id: UUID = Field(..., description="Comment ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    page_id: Optional[UUID] = Field(None, description="Page ID")
    blog_id: Optional[UUID] = Field(None, description="Blog post ID")
    comment_id: str = Field(..., description="Confluence comment ID")
    content: str = Field(..., description="Comment content")
    content_format: Optional[str] = Field(None, description="Content format")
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

class ConfluenceAttachmentResponse(BaseModel):
    """Confluence attachment response"""
    id: UUID = Field(..., description="Attachment ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    page_id: Optional[UUID] = Field(None, description="Page ID")
    blog_id: Optional[UUID] = Field(None, description="Blog post ID")
    attachment_id: str = Field(..., description="Confluence attachment ID")
    filename: str = Field(..., description="Filename")
    media_type: Optional[str] = Field(None, description="MIME type")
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
# Sync Schemas
# ============================================================================

class ConfluenceSyncInitRequest(BaseModel):
    """Sync initialization request"""
    sync_type: SyncTypeSchema = Field(..., description="Type of sync")
    space_ids: Optional[List[UUID]] = Field(None, description="Specific spaces to sync")
    full_refresh: bool = Field(False, description="Force full refresh")


class ConfluenceSyncStatusResponse(BaseModel):
    """Sync status response"""
    id: UUID = Field(..., description="Sync ID")
    org_id: UUID = Field(..., description="Organization ID")
    workspace_id: UUID = Field(..., description="Workspace ID")
    sync_type: SyncTypeSchema = Field(..., description="Type of sync")
    status: SyncStatusSchema = Field(..., description="Sync status")
    started_at: datetime = Field(..., description="Start time")
    completed_at: Optional[datetime] = Field(None, description="Completion time")
    estimated_completion: Optional[datetime] = Field(None, description="Estimated completion")
    spaces_synced: int = Field(..., description="Spaces synced")
    pages_synced: int = Field(..., description="Pages synced")
    blog_posts_synced: int = Field(..., description="Blog posts synced")
    comments_synced: int = Field(..., description="Comments synced")
    attachments_synced: int = Field(..., description="Attachments synced")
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

class ConfluenceMetricsResponse(BaseModel):
    """Confluence connector metrics"""
    # Workspace metrics
    total_workspaces: int = Field(..., description="Total connected workspaces")
    active_workspaces: int = Field(..., description="Active workspaces")
    
    # Space metrics
    total_spaces: int = Field(..., description="Total spaces discovered")
    selected_spaces: int = Field(..., description="Spaces selected for sync")
    
    # Page metrics
    total_pages: int = Field(..., description="Total pages synchronized")
    synced_pages: int = Field(..., description="Pages synced to knowledge base")
    
    # Blog metrics
    total_blog_posts: int = Field(..., description="Total blog posts synchronized")
    synced_blog_posts: int = Field(..., description="Blog posts synced to knowledge base")
    
    # Content metrics
    total_comments: int = Field(..., description="Total comments synchronized")
    total_attachments: int = Field(..., description="Total attachments synchronized")
    processed_attachments: int = Field(..., description="Attachments processed")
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


# ============================================================================
# MCP Tool Schemas
# ============================================================================

class ConfluenceMCPSearchPagesRequest(BaseModel):
    """MCP search pages request"""
    query: str = Field(..., description="Search query")
    space_keys: Optional[List[str]] = Field(None, description="Filter by spaces")
    labels: Optional[List[str]] = Field(None, description="Filter by labels")
    limit: int = Field(10, ge=1, le=50, description="Maximum results")


class ConfluenceMCPReadPageRequest(BaseModel):
    """MCP read page request"""
    page_id: str = Field(..., description="Page ID")
    include_comments: bool = Field(True, description="Include comments")
    include_attachments: bool = Field(False, description="Include attachments metadata")


class ConfluenceMCPReadSpaceRequest(BaseModel):
    """MCP read space request"""
    space_key: str = Field(..., description="Space key")


class ConfluenceMCPDownloadAttachmentRequest(BaseModel):
    """MCP download attachment request"""
    attachment_id: str = Field(..., description="Attachment ID")


# ============================================================================
# AI Agent Integration Schemas
# ============================================================================

class ConfluenceKnowledgeQueryRequest(BaseModel):
    """Knowledge query request for AI agents"""
    query: str = Field(..., description="Natural language query")
    space_keys: Optional[List[str]] = Field(None, description="Filter by spaces")
    time_range: Optional[str] = Field(None, description="Time range filter")
    limit: int = Field(10, ge=1, le=20, description="Maximum results")
    include_citations: bool = Field(True, description="Include citations")


class ConfluenceKnowledgeResponse(BaseModel):
    """Knowledge response for AI agents"""
    query: str = Field(..., description="Original query")
    results: List[ConfluencePageResponse] = Field(..., description="Matching pages")
    total_results: int = Field(..., description="Total matching pages")
    citations: Optional[List[Dict[str, Any]]] = Field(None, description="Citation data")
    context: Optional[str] = Field(None, description="Relevant context excerpt")


class ConfluencePageCitationRequest(BaseModel):
    """Page citation request"""
    page_id: str = Field(..., description="Page ID")
    format: str = Field("markdown", description="Citation format")


class ConfluencePageCitationResponse(BaseModel):
    """Page citation response"""
    page_id: str = Field(..., description="Page ID")
    page_title: str = Field(..., description="Page title")
    citation: str = Field(..., description="Formatted citation")
    metadata: Dict[str, Any] = Field(..., description="Citation metadata")