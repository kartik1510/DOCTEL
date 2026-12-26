"""GitHub API schemas.

Per Sprint 8 requirements for GitHub MCP Connector.
Defines request and response models for GitHub integration API.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, HttpUrl, field_validator


# =============================================================================
# Connection Schemas
# =============================================================================


class GitHubOAuthCallbackRequest(BaseModel):
    """Request schema for GitHub OAuth callback."""
    code: str = Field(..., description="OAuth authorization code")
    state: str | None = Field(None, description="OAuth state parameter")


class GitHubOAuthUrlResponse(BaseModel):
    """Response schema for GitHub OAuth URL."""
    oauth_url: str = Field(..., description="GitHub OAuth authorization URL")
    state: str = Field(..., description="OAuth state parameter")


class GitHubConnectionResponse(BaseModel):
    """Response schema for GitHub connection."""
    id: uuid.UUID = Field(..., description="Connection ID")
    github_username: str = Field(..., description="GitHub username")
    github_email: str | None = Field(None, description="GitHub email")
    status: str = Field(..., description="Connection status")
    scopes: list[str] = Field(default_factory=list, description="OAuth scopes granted")
    last_used_at: datetime | None = Field(None, description="Last used timestamp")
    last_sync_at: datetime | None = Field(None, description="Last sync timestamp")
    created_at: datetime = Field(..., description="Connection creation timestamp")
    last_error: str | None = Field(None, description="Last error message")


class GitHubConnectionCreate(BaseModel):
    """Request schema for creating GitHub connection."""
    oauth_code: str = Field(..., description="OAuth authorization code")
    state: str = Field(..., description="OAuth state parameter")


class GitHubConnectionUpdate(BaseModel):
    """Request schema for updating GitHub connection."""
    status: str | None = Field(None, description="Connection status")


# =============================================================================
# Repository Schemas
# =============================================================================


class GitHubRepositoryResponse(BaseModel):
    """Response schema for GitHub repository."""
    id: uuid.UUID = Field(..., description="Repository ID")
    connection_id: uuid.UUID = Field(..., description="Connection ID")
    github_repository_id: int = Field(..., description="GitHub repository ID")
    repository_name: str = Field(..., description="Repository name")
    repository_full_name: str = Field(..., description="Repository full name")
    repository_url: str = Field(..., description="Repository URL")
    default_branch: str = Field(..., description="Default branch")
    sync_branches: list[str] = Field(default_factory=list, description="Branches to sync")
    
    # Sync settings
    is_active: bool = Field(..., description="Is repository active")
    sync_enabled: bool = Field(..., description="Is sync enabled")
    auto_sync_enabled: bool = Field(..., description="Is auto sync enabled")
    sync_content_types: list[str] = Field(default_factory=list, description="Content types to sync")
    
    # Sync status
    sync_status: str = Field(..., description="Current sync status")
    last_sync_at: datetime | None = Field(None, description="Last sync timestamp")
    last_successful_sync_at: datetime | None = Field(None, description="Last successful sync timestamp")
    next_sync_at: datetime | None = Field(None, description="Next scheduled sync timestamp")
    
    # Sync progress
    total_files: int = Field(..., description="Total files to sync")
    synced_files: int = Field(..., description="Successfully synced files")
    failed_files: int = Field(..., description="Failed files")
    
    # Repository metadata
    description: str | None = Field(None, description="Repository description")
    language: str | None = Field(None, description="Primary language")
    stargazers_count: int = Field(..., description="Number of stars")
    forks_count: int = Field(..., description="Number of forks")
    open_issues_count: int = Field(..., description="Number of open issues")
    is_private: bool = Field(..., description="Is repository private")
    
    # Webhook
    webhook_enabled: bool = Field(..., description="Is webhook enabled")
    
    # Sync schedule
    sync_interval_hours: int = Field(..., description="Sync interval in hours")
    
    created_at: datetime = Field(..., description="Repository creation timestamp")
    updated_at: datetime = Field(..., description="Repository update timestamp")


class GitHubRepositoryCreate(BaseModel):
    """Request schema for adding repository."""
    github_repository_id: int = Field(..., description="GitHub repository ID")
    repository_name: str = Field(..., description="Repository name")
    repository_full_name: str = Field(..., description="Repository full name")
    repository_url: str = Field(..., description="Repository URL")
    default_branch: str = Field(default="main", description="Default branch")
    sync_branches: list[str] = Field(default_factory=list, description="Branches to sync")
    sync_content_types: list[str] = Field(
        default_factory=lambda: ["source_code", "readme", "markdown", "issue", "pull_request"],
        description="Content types to sync"
    )
    sync_interval_hours: int = Field(default=24, description="Sync interval in hours")
    webhook_enabled: bool = Field(default=True, description="Enable webhook")


class GitHubRepositoryUpdate(BaseModel):
    """Request schema for updating repository."""
    sync_enabled: bool | None = Field(None, description="Enable/disable sync")
    auto_sync_enabled: bool | None = Field(None, description="Enable/disable auto sync")
    sync_branches: list[str] | None = Field(None, description="Branches to sync")
    sync_content_types: list[str] | None = Field(None, description="Content types to sync")
    sync_interval_hours: int | None = Field(None, description="Sync interval in hours")
    webhook_enabled: bool | None = Field(None, description="Enable/disable webhook")


class GitHubRepositoryDiscoveryResponse(BaseModel):
    """Response schema for repository discovery."""
    github_repository_id: int = Field(..., description="GitHub repository ID")
    repository_name: str = Field(..., description="Repository name")
    repository_full_name: str = Field(..., description="Repository full name")
    description: str | None = Field(None, description="Repository description")
    language: str | None = Field(None, description="Primary language")
    stargazers_count: int = Field(..., description="Number of stars")
    forks_count: int = Field(..., description="Number of forks")
    open_issues_count: int = Field(..., description="Number of open issues")
    is_private: bool = Field(..., description="Is repository private")
    permissions: dict[str, bool] = Field(..., description="Repository permissions")
    default_branch: str = Field(..., description="Default branch")
    updated_at: datetime = Field(..., description="Last update timestamp")


class GitHubBranchResponse(BaseModel):
    """Response schema for repository branches."""
    name: str = Field(..., description="Branch name")
    commit_sha: str = Field(..., description="Latest commit SHA")
    commit_message: str | None = Field(None, description="Latest commit message")
    protected: bool = Field(..., description="Is branch protected")


# =============================================================================
# Sync Schemas
# =============================================================================


class GitHubSyncRequest(BaseModel):
    """Request schema for triggering sync."""
    sync_type: str = Field(default="manual", description="Sync type: 'initial', 'incremental', 'manual'")
    branch: str | None = Field(None, description="Specific branch to sync")
    force_full_sync: bool = Field(default=False, description="Force full re-sync")


class GitHubSyncResponse(BaseModel):
    """Response schema for sync operation."""
    sync_id: uuid.UUID = Field(..., description="Sync operation ID")
    repository_id: uuid.UUID = Field(..., description="Repository ID")
    sync_type: str = Field(..., description="Sync type")
    status: str = Field(..., description="Sync status")
    started_at: datetime | None = Field(None, description="Sync start time")
    estimated_completion: datetime | None = Field(None, description="Estimated completion time")


class GitHubSyncHistoryResponse(BaseModel):
    """Response schema for sync history."""
    id: uuid.UUID = Field(..., description="Sync history ID")
    repository_id: uuid.UUID = Field(..., description="Repository ID")
    sync_type: str = Field(..., description="Sync type")
    status: str = Field(..., description="Sync status")
    started_at: datetime | None = Field(None, description="Sync start time")
    completed_at: datetime | None = Field(None, description="Sync completion time")
    duration_seconds: int | None = Field(None, description="Sync duration in seconds")
    
    # Statistics
    files_processed: int = Field(..., description="Total files processed")
    files_succeeded: int = Field(..., description="Successfully processed files")
    files_failed: int = Field(..., description="Failed files")
    files_skipped: int = Field(..., description="Skipped files")
    content_stats: dict[str, int] = Field(default_factory=dict, description="Content type stats")
    
    # Details
    branch: str | None = Field(None, description="Branch synced")
    commit_sha: str | None = Field(None, description="Commit SHA")
    commit_message: str | None = Field(None, description="Commit message")
    triggered_by: str | None = Field(None, description="Trigger source")
    
    # Error info
    error_message: str | None = Field(None, description="Error message")
    retry_count: int = Field(..., description="Retry count")
    
    created_at: datetime = Field(..., description="Sync creation timestamp")


# =============================================================================
# Webhook Schemas
# =============================================================================


class GitHubWebhookResponse(BaseModel):
    """Response schema for webhook configuration."""
    id: uuid.UUID = Field(..., description="Webhook ID")
    connection_id: uuid.UUID = Field(..., description="Connection ID")
    repository_id: uuid.UUID = Field(..., description="Repository ID")
    webhook_id: int | None = Field(None, description="GitHub webhook ID")
    webhook_url: str = Field(..., description="Webhook URL")
    events: list[str] = Field(default_factory=list, description="Webhook events")
    is_active: bool = Field(..., description="Is webhook active")
    last_delivery_at: datetime | None = Field(None, description="Last delivery timestamp")
    
    # Statistics
    total_deliveries: int = Field(..., description="Total deliveries")
    successful_deliveries: int = Field(..., description="Successful deliveries")
    failed_deliveries: int = Field(..., description="Failed deliveries")
    
    created_at: datetime = Field(..., description="Webhook creation timestamp")


class GitHubWebhookCreate(BaseModel):
    """Request schema for creating webhook."""
    events: list[str] = Field(
        default=["push", "pull_request", "issues", "release"],
        description="Webhook events to subscribe to"
    )


class GitHubWebhookUpdate(BaseModel):
    """Request schema for updating webhook."""
    events: list[str] | None = Field(None, description="Webhook events")
    is_active: bool | None = Field(None, description="Enable/disable webhook")


# =============================================================================
# Metrics Schemas
# =============================================================================


class GitHubMetricsResponse(BaseModel):
    """Response schema for GitHub metrics."""
    metric_date: datetime = Field(..., description="Metric date")
    
    # Connection metrics
    active_connections: int = Field(..., description="Active connections")
    total_connections: int = Field(..., description="Total connections")
    
    # Repository metrics
    active_repositories: int = Field(..., description="Active repositories")
    total_repositories: int = Field(..., description="Total repositories")
    
    # Sync metrics
    syncs_completed: int = Field(..., description="Completed syncs")
    syncs_failed: int = Field(..., description="Failed syncs")
    syncs_cancelled: int = Field(..., description="Cancelled syncs")
    
    # File metrics
    files_indexed: int = Field(..., description="Files indexed")
    files_failed: int = Field(..., description="Files failed")
    
    # Performance metrics
    avg_sync_duration_seconds: float | None = Field(None, description="Average sync duration")
    avg_webhook_latency_ms: int | None = Field(None, description="Average webhook latency")
    
    # API usage
    api_calls_made: int = Field(..., description="API calls made")
    api_rate_limit_hits: int = Field(..., description="Rate limit hits")
    
    # Webhook metrics
    webhooks_received: int = Field(..., description="Webhooks received")
    webhooks_processed: int = Field(..., description="Webhooks processed")
    webhooks_failed: int = Field(..., description="Webhooks failed")
    
    # Content type breakdown
    content_type_stats: dict[str, int] = Field(default_factory=dict, description="Content type stats")


# =============================================================================
# List and Paginated Responses
# =============================================================================


class GitHubConnectionListResponse(BaseModel):
    """Response schema for connection list."""
    connections: list[GitHubConnectionResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of connections")
    page: int = Field(..., description="Current page")
    page_size: int = Field(..., description="Page size")


class GitHubRepositoryListResponse(BaseModel):
    """Response schema for repository list."""
    repositories: list[GitHubRepositoryResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of repositories")
    page: int = Field(..., description="Current page")
    page_size: int = Field(..., description="Page size")


class GitHubSyncHistoryListResponse(BaseModel):
    """Response schema for sync history list."""
    sync_history: list[GitHubSyncHistoryResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of sync records")
    page: int = Field(..., description="Current page")
    page_size: int = Field(..., description="Page size")


class GitHubRepositoryDiscoveryListResponse(BaseModel):
    """Response schema for discovered repositories."""
    repositories: list[GitHubRepositoryDiscoveryResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of repositories")


class GitHubBranchListResponse(BaseModel):
    """Response schema for repository branches."""
    branches: list[GitHubBranchResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of branches")


# =============================================================================
# Error Schemas
# =============================================================================


class GitHubErrorResponse(BaseModel):
    """Response schema for GitHub errors."""
    error: str = Field(..., description="Error type")
    message: str = Field(..., description="Error message")
    details: dict[str, Any] | None = Field(None, description="Additional error details")
    github_error: str | None = Field(None, description="Original GitHub error message")