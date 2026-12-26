"""
Slack Schemas - Pydantic models for request/response validation

Schemas for Slack workspace, channel, message, thread, attachment, user,
OAuth tokens, sync status, and metrics operations.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any
from enum import Enum
from uuid import UUID
from pydantic import BaseModel, Field, validator, HttpUrl, EmailStr, SecretStr
from pydantic.types import conint, constr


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


# OAuth Schemas
class SlackOAuthInitRequest(BaseModel):
    """Request to initiate OAuth flow"""
    org_id: UUID = Field(..., description="Organization ID")
    redirect_uri: str = Field(..., description="OAuth callback URL")
    scopes: List[str] = Field(
        default=["channels:read", "channels:history", "files:read", "users:read", "chat:read"],
        description="OAuth scopes to request"
    )
    state: Optional[str] = Field(None, description="State parameter for CSRF protection")


class SlackOAuthCallbackRequest(BaseModel):
    """OAuth callback request"""
    code: str = Field(..., description="OAuth authorization code")
    state: Optional[str] = Field(None, description="State parameter from initial request")
    error: Optional[str] = Field(None, description="OAuth error if present")


class SlackOAuthTokenResponse(BaseModel):
    """OAuth token response"""
    access_token: str
    refresh_token: Optional[str]
    expires_in: Optional[int]
    scope: str


class SlackOAuthResponse(BaseModel):
    """OAuth connection response"""
    workspace_id: str
    workspace_name: str
    connection_status: str
    bot_user_id: str
    granted_scopes: List[str]


# Workspace Schemas
class SlackWorkspaceBase(BaseModel):
    """Base workspace schema"""
    workspace_id: str = Field(..., description="Slack workspace ID")
    workspace_name: str = Field(..., description="Workspace name")
    workspace_url: Optional[str] = Field(None, description="Workspace URL")
    domain: Optional[str] = Field(None, description="Workspace domain")
    is_active: bool = Field(default=True, description="Whether workspace is active")


class SlackWorkspaceCreate(SlackWorkspaceBase):
    """Create workspace request"""
    org_id: UUID = Field(..., description="Organization ID")


class SlackWorkspaceUpdate(BaseModel):
    """Update workspace request"""
    sync_frequency: Optional[int] = Field(None, ge=1, le=168, description="Sync frequency in hours (1-168)")
    is_active: Optional[bool] = Field(None, description="Whether workspace is active")


class SlackWorkspaceResponse(SlackWorkspaceBase):
    """Workspace response"""
    id: UUID
    org_id: UUID
    bot_user_id: Optional[str]
    bot_scopes: Optional[List[str]]
    team_icon: Optional[Dict[str, Any]]
    connection_status: str
    last_sync_at: Optional[datetime]
    last_sync_status: Optional[SyncStatus]
    sync_frequency: int
    error_message: Optional[str]
    created_at: datetime
    updated_at: datetime
    
    class Config:
        orm_mode = True


class SlackWorkspaceListResponse(BaseModel):
    """List workspaces response"""
    workspaces: List[SlackWorkspaceResponse]
    total: int
    page: int
    page_size: int


# Channel Schemas
class SlackChannelBase(BaseModel):
    """Base channel schema"""
    channel_id: str = Field(..., description="Slack channel ID")
    channel_name: str = Field(..., description="Channel name")
    channel_type: Optional[SlackChannelType] = Field(None, description="Channel type")
    topic: Optional[str] = Field(None, description="Channel topic")
    purpose: Optional[str] = Field(None, description="Channel purpose")
    is_archived: bool = Field(default=False, description="Whether channel is archived")
    is_shared: bool = Field(default=False, description="Whether channel is shared")
    is_private: bool = Field(default=False, description="Whether channel is private")


class SlackChannelCreate(SlackChannelBase):
    """Create channel request (for internal use)"""
    workspace_id: UUID = Field(..., description="Workspace ID")


class SlackChannelUpdate(BaseModel):
    """Update channel request"""
    is_selected: bool = Field(..., description="Whether to sync this channel")


class SlackChannelResponse(SlackChannelBase):
    """Channel response"""
    id: UUID
    org_id: UUID
    workspace_id: UUID
    is_selected: bool
    member_count: int
    last_message_at: Optional[datetime]
    last_sync_at: Optional[datetime]
    synced_at: Optional[datetime]
    created_at: Optional[datetime]
    created_at_local: datetime
    updated_at: datetime
    
    class Config:
        orm_mode = True


class SlackChannelListResponse(BaseModel):
    """List channels response"""
    channels: List[SlackChannelResponse]
    total: int
    page: int
    page_size: int


class SlackChannelSelectRequest(BaseModel):
    """Select channels for sync request"""
    channel_ids: List[UUID] = Field(..., min_items=1, description="Channel IDs to select for sync")


# User Schemas
class SlackUserBase(BaseModel):
    """Base user schema"""
    slack_user_id: str = Field(..., description="Slack user ID")
    slack_username: Optional[str] = Field(None, description="Slack username")
    display_name: Optional[str] = Field(None, description="Display name")
    real_name: Optional[str] = Field(None, description="Real name")
    email: Optional[EmailStr] = Field(None, description="Email address")
    avatar_url: Optional[HttpUrl] = Field(None, description="Avatar URL")
    is_bot: bool = Field(default=False, description="Whether user is a bot")
    is_admin: bool = Field(default=False, description="Whether user is admin")
    is_owner: bool = Field(default=False, description="Whether user is owner")


class SlackUserResponse(SlackUserBase):
    """User response"""
    id: UUID
    org_id: UUID
    workspace_id: UUID
    internal_user_id: Optional[UUID]
    created_at: Optional[datetime]
    synced_at: Optional[datetime]
    created_at_local: datetime
    updated_at: datetime
    
    class Config:
        orm_mode = True


class SlackUserListResponse(BaseModel):
    """List users response"""
    users: List[SlackUserResponse]
    total: int
    page: int
    page_size: int


# Message Schemas
class SlackMessageBase(BaseModel):
    """Base message schema"""
    message_id: str = Field(..., description="Slack message ID")
    message_type: Optional[SlackMessageType] = Field(None, description="Message type")
    text: Optional[str] = Field(None, description="Message text")
    permalink: Optional[str] = Field(None, description="Message permalink")
    timestamp: Optional[str] = Field(None, description="Slack timestamp")


class SlackMessageResponse(SlackMessageBase):
    """Message response"""
    id: UUID
    org_id: UUID
    workspace_id: UUID
    channel_id: UUID
    user_id: Optional[UUID]
    raw_text: Optional[str]
    created_at: Optional[datetime]
    synced_at: Optional[datetime]
    created_at_local: datetime
    updated_at: datetime
    
    class Config:
        orm_mode = True


class SlackMessageListResponse(BaseModel):
    """List messages response"""
    messages: List[SlackMessageResponse]
    total: int
    page: int
    page_size: int


# Thread Schemas
class SlackThreadBase(BaseModel):
    """Base thread schema"""
    thread_id: Optional[str] = Field(None, description="Slack thread ID")
    reply_count: int = Field(default=0, description="Number of replies")
    reply_users_count: int = Field(default=0, description="Number of unique users who replied")
    last_reply_at: Optional[datetime] = Field(None, description="Last reply timestamp")
    is_subscribed: bool = Field(default=False, description="Whether subscribed to thread")


class SlackThreadResponse(SlackThreadBase):
    """Thread response"""
    id: UUID
    org_id: UUID
    workspace_id: UUID
    channel_id: UUID
    parent_message_id: UUID
    synced_at: Optional[datetime]
    created_at_local: datetime
    updated_at: datetime
    
    class Config:
        orm_mode = True


# Attachment Schemas
class SlackAttachmentBase(BaseModel):
    """Base attachment schema"""
    attachment_id: str = Field(..., description="Slack attachment ID")
    file_id: Optional[str] = Field(None, description="Slack file ID")
    filename: Optional[str] = Field(None, description="Original filename")
    file_type: Optional[str] = Field(None, description="File type")
    file_size: Optional[int] = Field(None, description="File size in bytes")
    title: Optional[str] = Field(None, description="Attachment title")
    description: Optional[str] = Field(None, description="Attachment description")


class SlackAttachmentResponse(SlackAttachmentBase):
    """Attachment response"""
    id: UUID
    org_id: UUID
    workspace_id: UUID
    channel_id: UUID
    message_id: UUID
    file_url: Optional[str]
    permalink: Optional[str]
    thumb_url: Optional[str]
    is_external: bool
    external_url: Optional[str]
    is_public: bool
    mimetype: Optional[str]
    pretty_type: Optional[str]
    document_id: Optional[UUID]
    synced_at: Optional[datetime]
    created_at_local: datetime
    updated_at: datetime
    
    class Config:
        orm_mode = True


# Sync Schemas
class SlackSyncRequest(BaseModel):
    """Sync request"""
    sync_type: SyncType = Field(..., description="Type of sync to perform")
    channel_ids: Optional[List[UUID]] = Field(None, description="Specific channels to sync (optional)")
    force_full: bool = Field(default=False, description="Force full sync regardless of sync status")


class SlackSyncResponse(BaseModel):
    """Sync response"""
    sync_id: UUID
    workspace_id: UUID
    sync_type: SyncType
    sync_status: SyncStatus
    items_processed: int
    items_total: int
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    estimated_completion: Optional[datetime]


class SlackSyncStatusResponse(BaseModel):
    """Sync status response"""
    sync_id: UUID
    workspace_id: UUID
    resource_type: str
    resource_id: Optional[str]
    sync_type: SyncType
    sync_status: SyncStatus
    items_processed: int
    items_total: int
    progress_percentage: float
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    estimated_completion: Optional[datetime]
    error_message: Optional[str]
    metadata: Optional[Dict[str, Any]]


class SlackSyncListResponse(BaseModel):
    """List sync operations response"""
    syncs: List[SlackSyncStatusResponse]
    total: int
    page: int
    page_size: int


# Metrics Schemas
class SlackWorkspaceMetrics(BaseModel):
    """Workspace metrics"""
    workspace_id: str
    workspace_name: str
    channels_indexed: int
    channels_selected: int
    total_messages: int
    total_threads: int
    total_attachments: int
    total_users: int
    last_sync_at: Optional[datetime]
    sync_status: Optional[SyncStatus]
    storage_used_bytes: int
    api_calls_today: int
    error_rate: float


class SlackSyncMetrics(BaseModel):
    """Sync performance metrics"""
    workspace_id: str
    average_sync_latency_seconds: float
    last_sync_duration_seconds: float
    sync_frequency_hours: int
    next_scheduled_sync: Optional[datetime]
    events_processed_today: int
    event_processing_latency_ms: float


class SlackConnectorMetrics(BaseModel):
    """Overall connector metrics"""
    total_workspaces: int
    active_workspaces: int
    total_channels_indexed: int
    total_messages_synced: int
    total_attachments_processed: int
    average_sync_latency_seconds: float
    api_quota_usage_percentage: float
    error_rate_percentage: float
    uptime_percentage: float
    storage_used_bytes: int


class SlackMetricsResponse(BaseModel):
    """Metrics response"""
    org_id: UUID
    workspace_metrics: List[SlackWorkspaceMetrics]
    sync_metrics: List[SlackSyncMetrics]
    connector_metrics: SlackConnectorMetrics
    generated_at: datetime


# MCP Tool Schemas
class SlackMCPReadChannelRequest(BaseModel):
    """MCP tool: Read channel"""
    workspace_id: str = Field(..., description="Workspace ID")
    channel_id: str = Field(..., description="Channel ID")
    limit: Optional[int] = Field(default=100, ge=1, le=1000, description="Number of messages to retrieve")
    include_threads: bool = Field(default=True, description="Include thread replies")


class SlackMCPSearchMessagesRequest(BaseModel):
    """MCP tool: Search messages"""
    workspace_id: str = Field(..., description="Workspace ID")
    query: str = Field(..., description="Search query")
    channel_ids: Optional[List[str]] = Field(None, description="Channel IDs to search (optional)")
    limit: Optional[int] = Field(default=50, ge=1, le=500, description="Number of results")
    user_ids: Optional[List[str]] = Field(None, description="User IDs to filter by")
    start_date: Optional[datetime] = Field(None, description="Start date for search")
    end_date: Optional[datetime] = Field(None, description="End date for search")


class SlackMCPReadThreadRequest(BaseModel):
    """MCP tool: Read thread"""
    workspace_id: str = Field(..., description="Workspace ID")
    channel_id: str = Field(..., description="Channel ID")
    thread_id: str = Field(..., description="Thread ID")


class SlackMCPDownloadAttachmentRequest(BaseModel):
    """MCP tool: Download attachment"""
    workspace_id: str = Field(..., description="Workspace ID")
    file_id: str = Field(..., description="File ID")


class SlackMCPListChannelsRequest(BaseModel):
    """MCP tool: List channels"""
    workspace_id: str = Field(..., description="Workspace ID")
    channel_type: Optional[SlackChannelType] = Field(None, description="Filter by channel type")
    include_archived: bool = Field(default=False, description="Include archived channels")
    limit: Optional[int] = Field(default=100, ge=1, le=1000, description="Number of channels")


class SlackMCPSearchConversationsRequest(BaseModel):
    """MCP tool: Search conversations"""
    workspace_id: str = Field(..., description="Workspace ID")
    query: str = Field(..., description="Search query")
    limit: Optional[int] = Field(default=50, ge=1, le=500, description="Number of results")


# Error Schemas
class SlackErrorResponse(BaseModel):
    """Standard error response"""
    error: str = Field(..., description="Error type")
    message: str = Field(..., description="Error message")
    details: Optional[Dict[str, Any]] = Field(None, description="Additional error details")
    workspace_id: Optional[str] = Field(None, description="Related workspace ID if applicable")
    channel_id: Optional[str] = Field(None, description="Related channel ID if applicable")


# Event Schemas
class SlackEvent(BaseModel):
    """Base Slack event schema"""
    type: str = Field(..., description="Event type")
    team_id: str = Field(..., description="Workspace ID")
    event_ts: str = Field(..., description="Event timestamp")


class SlackMessageEvent(SlackEvent):
    """Message event"""
    type: str = Field(default="message", description="Event type")
    channel: str = Field(..., description="Channel ID")
    user: Optional[str] = Field(None, description="User ID")
    text: Optional[str] = Field(None, description="Message text")
    ts: str = Field(..., description="Message timestamp")
    thread_ts: Optional[str] = Field(None, description="Thread timestamp if reply")
    files: Optional[List[Dict[str, Any]]] = Field(None, description="File attachments")
    attachments: Optional[List[Dict[str, Any]]] = Field(None, description="Message attachments")


class SlackFileEvent(SlackEvent):
    """File event"""
    type: str = Field(default="file_created", description="Event type")
    file_id: str = Field(..., description="File ID")
    file: Dict[str, Any] = Field(..., description="File details")


class SlackAppMentionEvent(SlackEvent):
    """App mention event"""
    type: str = Field(default="app_mention", description="Event type")
    user: str = Field(..., description="User ID")
    text: str = Field(..., description="Mention text")
    ts: str = Field(..., description="Timestamp")
    channel: str = Field(..., description="Channel ID")
    thread_ts: Optional[str] = Field(None, description="Thread timestamp")


class SlackEventVerificationRequest(BaseModel):
    """URL verification request from Slack"""
    type: str = Field(default="url_verification", description="Event type")
    challenge: str = Field(..., description="Challenge string")
    token: str = Field(..., description="Verification token")


class SlackEventCallbackRequest(BaseModel):
    """Event callback request from Slack"""
    token: str = Field(..., description="Verification token")
    team_id: str = Field(..., description="Workspace ID")
    api_app_id: str = Field(..., description="App ID")
    event: Union[SlackMessageEvent, SlackFileEvent, SlackAppMentionEvent, SlackEvent] = Field(..., description="Event payload")
    type: str = Field(default="event_callback", description="Callback type")
    event_id: str = Field(..., description="Event ID")
    event_time: int = Field(..., description="Event time")
    event_context: Optional[str] = Field(None, description="Event context")


# AI Agent Integration Schemas
class SlackKnowledgeQueryRequest(BaseModel):
    """AI Agent: Query Slack knowledge"""
    workspace_id: str = Field(..., description="Workspace ID")
    query: str = Field(..., description="Query text")
    channel_ids: Optional[List[str]] = Field(None, description="Channel IDs to search (optional)")
    limit: Optional[int] = Field(default=10, ge=1, le=50, description="Number of results")
    include_context: bool = Field(default=True, description="Include message context")


class SlackKnowledgeResult(BaseModel):
    """AI Agent: Knowledge search result"""
    message_id: str
    channel_id: str
    channel_name: str
    user: Optional[SlackUserResponse]
    text: str
    timestamp: str
    permalink: Optional[str]
    relevance_score: float
    citations: List[str]
    context: Optional[Dict[str, Any]]


class SlackKnowledgeQueryResponse(BaseModel):
    """AI Agent: Knowledge query response"""
    query: str
    results: List[SlackKnowledgeResult]
    total_found: int
    search_time_ms: float
    workspace_id: str


# Citation Schemas
class SlackMessageCitation(BaseModel):
    """Message citation for AI responses"""
    message_id: str
    channel_id: str
    channel_name: str
    message_text: str
    user: Optional[str]
    timestamp: str
    permalink: Optional[str]


# Validators
class SlackChannelValidator(BaseModel):
    """Channel validator for selection"""
    channel_id: str
    channel_name: str
    can_access: bool
    reason: Optional[str]
    member_count: int
    is_archived: bool


# Import Union for type hints
from typing import Union