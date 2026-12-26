"""Google Drive API schemas.

Per Sprint 9 requirements for Google Drive MCP Connector.
Defines request and response models for Google Drive integration API.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


# =============================================================================
# Connection Schemas
# =============================================================================


class GoogleDriveOAuthCallbackRequest(BaseModel):
    """Request schema for Google Drive OAuth callback."""
    code: str = Field(..., description="OAuth authorization code")
    state: str | None = Field(None, description="OAuth state parameter")


class GoogleDriveOAuthUrlResponse(BaseModel):
    """Response schema for Google Drive OAuth URL."""
    oauth_url: str = Field(..., description="Google OAuth authorization URL")
    state: str = Field(..., description="OAuth state parameter")


class GoogleDriveConnectionResponse(BaseModel):
    """Response schema for Google Drive connection."""
    id: uuid.UUID = Field(..., description="Connection ID")
    google_email: str = Field(..., description="Google email")
    google_name: str = Field(..., description="Google user name")
    google_picture_url: str | None = Field(None, description="Google profile picture URL")
    status: str = Field(..., description="Connection status")
    scopes: list[str] = Field(default_factory=list, description="OAuth scopes granted")
    last_used_at: datetime | None = Field(None, description="Last used timestamp")
    last_sync_at: datetime | None = Field(None, description="Last sync timestamp")
    created_at: datetime = Field(..., description="Connection creation timestamp")
    last_error: str | None = Field(None, description="Last error message")


class GoogleDriveConnectionCreate(BaseModel):
    """Request schema for creating Google Drive connection."""
    oauth_code: str = Field(..., description="OAuth authorization code")
    state: str = Field(..., description="OAuth state parameter")


class GoogleDriveConnectionUpdate(BaseModel):
    """Request schema for updating Google Drive connection."""
    status: str | None = Field(None, description="Connection status")


class GoogleDriveConnectionListResponse(BaseModel):
    """Response schema for listing Google Drive connections."""
    connections: list[GoogleDriveConnectionResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of connections")


# =============================================================================
# Drive Schemas
# =============================================================================


class GoogleDriveResponse(BaseModel):
    """Response schema for Google Drive."""
    id: uuid.UUID = Field(..., description="Drive ID")
    connection_id: uuid.UUID = Field(..., description="Connection ID")
    google_drive_id: str = Field(..., description="Google Drive ID")
    drive_name: str = Field(..., description="Drive name")
    drive_type: str = Field(..., description="Drive type (my_drive or shared_drive)")
    
    # Drive configuration
    is_active: bool = Field(..., description="Is drive active")
    sync_enabled: bool = Field(..., description="Is sync enabled")
    auto_sync_enabled: bool = Field(..., description="Is auto sync enabled")
    sync_interval_hours: int = Field(..., description="Sync interval in hours")
    
    # Drive metadata
    created_by_email: str | None = Field(None, description="Creator email")
    created_date: datetime | None = Field(None, description="Drive creation date")
    
    # Sync status
    last_sync_at: datetime | None = Field(None, description="Last sync timestamp")
    last_successful_sync_at: datetime | None = Field(None, description="Last successful sync timestamp")
    next_sync_at: datetime | None = Field(None, description="Next scheduled sync timestamp")
    
    # Webhook
    webhook_enabled: bool = Field(..., description="Is webhook enabled")
    
    # Error tracking
    last_sync_error: str | None = Field(None, description="Last sync error")
    last_sync_error_at: datetime | None = Field(None, description="Last sync error timestamp")
    
    # Timestamps
    created_at: datetime = Field(..., description="Drive creation timestamp")
    updated_at: datetime = Field(..., description="Drive update timestamp")


class GoogleDriveCreate(BaseModel):
    """Request schema for connecting Google Drive."""
    connection_id: uuid.UUID = Field(..., description="OAuth connection ID")
    google_drive_id: str = Field(..., description="Google Drive ID")
    drive_name: str = Field(..., description="Drive name")
    drive_type: str = Field(..., description="Drive type (my_drive or shared_drive)")
    sync_enabled: bool = Field(True, description="Enable sync")
    auto_sync_enabled: bool = Field(True, description="Enable auto sync")
    sync_interval_hours: int = Field(24, description="Sync interval in hours")
    webhook_enabled: bool = Field(True, description="Enable webhook")


class GoogleDriveUpdate(BaseModel):
    """Request schema for updating Google Drive."""
    is_active: bool | None = Field(None, description="Is drive active")
    sync_enabled: bool | None = Field(None, description="Is sync enabled")
    auto_sync_enabled: bool | None = Field(None, description="Is auto sync enabled")
    sync_interval_hours: int | None = Field(None, description="Sync interval in hours")
    webhook_enabled: bool | None = Field(None, description="Is webhook enabled")


class GoogleDriveListResponse(BaseModel):
    """Response schema for listing Google Drives."""
    drives: list[GoogleDriveResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of drives")


class GoogleDriveDiscoveryResponse(BaseModel):
    """Response schema for discovered Google Drive."""
    google_drive_id: str = Field(..., description="Google Drive ID")
    drive_name: str = Field(..., description="Drive name")
    drive_type: str = Field(..., description="Drive type (my_drive or shared_drive)")
    created_by_email: str | None = Field(None, description="Creator email")
    created_date: datetime | None = Field(None, description="Drive creation date")
    is_connected: bool = Field(False, description="Is drive already connected")


class GoogleDriveDiscoveryListResponse(BaseModel):
    """Response schema for listing discovered Google Drives."""
    drives: list[GoogleDriveDiscoveryResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of drives")


# =============================================================================
# Folder Schemas
# =============================================================================


class GoogleDriveFolderResponse(BaseModel):
    """Response schema for Google Drive folder."""
    id: uuid.UUID = Field(..., description="Folder ID")
    drive_id: uuid.UUID = Field(..., description="Drive ID")
    google_folder_id: str = Field(..., description="Google Folder ID")
    folder_name: str = Field(..., description="Folder name")
    folder_path: str | None = Field(None, description="Folder path")
    
    # Folder configuration
    is_active: bool = Field(..., description="Is folder active")
    sync_enabled: bool = Field(..., description="Is sync enabled")
    
    # Sync status
    sync_status: str = Field(..., description="Current sync status")
    total_files: int = Field(..., description="Total files to sync")
    synced_files: int = Field(..., description="Successfully synced files")
    failed_files: int = Field(..., description="Failed files")
    
    # Sync timing
    last_sync_at: datetime | None = Field(None, description="Last sync timestamp")
    last_successful_sync_at: datetime | None = Field(None, description="Last successful sync timestamp")
    
    # File types
    sync_file_types: list[str] = Field(default_factory=list, description="File types to sync")
    
    # Folder metadata
    created_by_email: str | None = Field(None, description="Creator email")
    created_date: datetime | None = Field(None, description="Folder creation date")
    modified_date: datetime | None = Field(None, description="Folder modification date")
    
    # Error tracking
    last_sync_error: str | None = Field(None, description="Last sync error")
    last_sync_error_at: datetime | None = Field(None, description="Last sync error timestamp")
    
    # Timestamps
    created_at: datetime = Field(..., description="Folder creation timestamp")
    updated_at: datetime = Field(..., description="Folder update timestamp")


class GoogleDriveFolderCreate(BaseModel):
    """Request schema for adding Google Drive folder for sync."""
    drive_id: uuid.UUID = Field(..., description="Drive ID")
    google_folder_id: str = Field(..., description="Google Folder ID")
    folder_name: str = Field(..., description="Folder name")
    folder_path: str | None = Field(None, description="Folder path")
    sync_enabled: bool = Field(True, description="Enable sync")
    sync_file_types: list[str] = Field(
        default_factory=lambda: [
            "google_doc", "google_sheet", "google_slides", 
            "pdf", "docx", "pptx", "xlsx", "txt", "markdown"
        ],
        description="File types to sync"
    )


class GoogleDriveFolderUpdate(BaseModel):
    """Request schema for updating Google Drive folder."""
    is_active: bool | None = Field(None, description="Is folder active")
    sync_enabled: bool | None = Field(None, description="Is sync enabled")
    sync_file_types: list[str] | None = Field(None, description="File types to sync")


class GoogleDriveFolderListResponse(BaseModel):
    """Response schema for listing Google Drive folders."""
    folders: list[GoogleDriveFolderResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of folders")


class GoogleDriveFolderDiscoveryResponse(BaseModel):
    """Response schema for discovered Google Drive folder."""
    google_folder_id: str = Field(..., description="Google Folder ID")
    folder_name: str = Field(..., description="Folder name")
    folder_path: str | None = Field(None, description="Folder path")
    created_by_email: str | None = Field(None, description="Creator email")
    created_date: datetime | None = Field(None, description="Folder creation date")
    modified_date: datetime | None = Field(None, description="Folder modification date")
    file_count: int = Field(0, description="Number of files in folder")
    is_synced: bool = Field(False, description="Is folder already synced")


class GoogleDriveFolderDiscoveryListResponse(BaseModel):
    """Response schema for listing discovered Google Drive folders."""
    folders: list[GoogleDriveFolderDiscoveryResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of folders")


# =============================================================================
# File Schemas
# =============================================================================


class GoogleDriveFileResponse(BaseModel):
    """Response schema for Google Drive file."""
    id: uuid.UUID = Field(..., description="File sync ID")
    folder_id: uuid.UUID = Field(..., description="Folder ID")
    google_file_id: str = Field(..., description="Google File ID")
    file_name: str = Field(..., description="File name")
    file_type: str = Field(..., description="File type")
    mime_type: str = Field(..., description="MIME type")
    file_size: int = Field(..., description="File size in bytes")
    google_version_id: str = Field(..., description="Google version ID")
    md5_checksum: str | None = Field(None, description="MD5 checksum")
    docintel_document_id: uuid.UUID | None = Field(None, description="DocIntel document ID")
    
    # Sync status
    sync_status: str = Field(..., description="Current sync status")
    last_sync_at: datetime | None = Field(None, description="Last sync timestamp")
    last_successful_sync_at: datetime | None = Field(None, description="Last successful sync timestamp")
    
    # Download tracking
    downloaded_at: datetime | None = Field(None, description="Download timestamp")
    download_attempts: int = Field(..., description="Download attempts")
    
    # File metadata
    created_by_email: str | None = Field(None, description="Creator email")
    created_date: datetime | None = Field(None, description="File creation date")
    modified_by_email: str | None = Field(None, description="Modifier email")
    modified_date: datetime | None = Field(None, description="File modification date")
    
    # Error tracking
    last_sync_error: str | None = Field(None, description="Last sync error")
    last_sync_error_at: datetime | None = Field(None, description="Last sync error timestamp")
    
    # Webhook tracking
    last_webhook_event_at: datetime | None = Field(None, description="Last webhook event timestamp")
    last_webhook_event_type: str | None = Field(None, description="Last webhook event type")
    
    # Timestamps
    created_at: datetime = Field(..., description="File sync creation timestamp")
    updated_at: datetime = Field(..., description="File sync update timestamp")


class GoogleDriveFileListResponse(BaseModel):
    """Response schema for listing Google Drive files."""
    files: list[GoogleDriveFileResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of files")


# =============================================================================
# Sync Schemas
# =============================================================================


class GoogleDriveSyncRequest(BaseModel):
    """Request schema for triggering sync."""
    drive_id: uuid.UUID = Field(..., description="Drive ID")
    folder_id: uuid.UUID | None = Field(None, description="Folder ID (null for drive-wide sync)")
    sync_type: str = Field("manual", description="Sync type (manual, initial, incremental)")
    force_full_sync: bool = Field(False, description="Force full re-sync")


class GoogleDriveSyncResponse(BaseModel):
    """Response schema for sync operation."""
    sync_id: uuid.UUID = Field(..., description="Sync operation ID")
    drive_id: uuid.UUID = Field(..., description="Drive ID")
    folder_id: uuid.UUID | None = Field(None, description="Folder ID")
    sync_type: str = Field(..., description="Sync type")
    status: str = Field(..., description="Sync status")
    started_at: datetime | None = Field(None, description="Sync start timestamp")
    completed_at: datetime | None = Field(None, description="Sync completion timestamp")
    duration_seconds: int | None = Field(None, description="Sync duration in seconds")
    
    # Sync statistics
    files_processed: int = Field(0, description="Files processed")
    files_succeeded: int = Field(0, description="Files successfully synced")
    files_failed: int = Field(0, description="Files failed to sync")
    files_skipped: int = Field(0, description="Files skipped")
    
    # Content type breakdown
    content_stats: dict[str, int] = Field(default_factory=dict, description="Content type statistics")
    
    # Trigger information
    triggered_by: str | None = Field(None, description="Trigger source")
    webhook_event_id: str | None = Field(None, description="Webhook event ID")
    
    # Error information
    error_message: str | None = Field(None, description="Error message")
    error_details: dict[str, Any] | None = Field(None, description="Error details")


class GoogleDriveSyncHistoryResponse(BaseModel):
    """Response schema for sync history."""
    id: uuid.UUID = Field(..., description="Sync history ID")
    drive_id: uuid.UUID = Field(..., description="Drive ID")
    folder_id: uuid.UUID | None = Field(None, description="Folder ID")
    sync_type: str = Field(..., description="Sync type")
    status: str = Field(..., description="Sync status")
    started_at: datetime | None = Field(None, description="Sync start timestamp")
    completed_at: datetime | None = Field(None, description="Sync completion timestamp")
    duration_seconds: int | None = Field(None, description="Sync duration in seconds")
    
    # Sync statistics
    files_processed: int = Field(..., description="Files processed")
    files_succeeded: int = Field(..., description="Files successfully synced")
    files_failed: int = Field(..., description="Files failed to sync")
    files_skipped: int = Field(..., description="Files skipped")
    
    # Content type breakdown
    content_stats: dict[str, int] = Field(default_factory=dict, description="Content type statistics")
    
    # Trigger information
    triggered_by: str | None = Field(None, description="Trigger source")
    triggered_by_user_id: uuid.UUID | None = Field(None, description="Trigger user ID")
    webhook_event_id: str | None = Field(None, description="Webhook event ID")
    
    # Error information
    error_message: str | None = Field(None, description="Error message")
    error_details: dict[str, Any] | None = Field(None, description="Error details")
    # ``retry_count``/``is_retry`` were added after the legacy rows landed;
    # newer rows are non-null but older rows may be NULL — keep these
    # optional so the response never 500s on a stale row.
    retry_count: int | None = Field(default=None, description="Retry count")
    is_retry: bool | None = Field(default=None, description="Is retry")

    # Timestamps
    created_at: datetime | None = Field(default=None, description="Sync history creation timestamp")
    updated_at: datetime | None = Field(default=None, description="Sync history update timestamp")


class GoogleDriveSyncHistoryListResponse(BaseModel):
    """Response schema for listing sync history."""
    sync_history: list[GoogleDriveSyncHistoryResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of sync operations")


# =============================================================================
# Webhook Schemas
# =============================================================================


class GoogleDriveWebhookCreate(BaseModel):
    """Request schema for creating webhook."""
    connection_id: uuid.UUID = Field(..., description="Connection ID")
    drive_id: uuid.UUID = Field(..., description="Drive ID")
    webhook_url: str = Field(..., description="Webhook URL")
    events: list[str] = Field(
        default_factory=lambda: ["files", "changes"],
        description="Events to monitor"
    )


class GoogleDriveWebhookResponse(BaseModel):
    """Response schema for webhook."""
    id: uuid.UUID = Field(..., description="Webhook ID")
    connection_id: uuid.UUID = Field(..., description="Connection ID")
    drive_id: uuid.UUID = Field(..., description="Drive ID")
    webhook_id: str | None = Field(None, description="Google webhook ID")
    webhook_url: str = Field(..., description="Webhook URL")
    webhook_channel_id: str | None = Field(None, description="Webhook channel ID")
    webhook_channel_token: str | None = Field(None, description="Webhook channel token")
    resource_id: str | None = Field(None, description="Resource ID")
    resource_uri: str | None = Field(None, description="Resource URI")
    events: list[str] = Field(default_factory=list, description="Events monitored")
    
    # Webhook expiration
    expiration: datetime | None = Field(None, description="Webhook expiration")
    
    # Webhook status
    is_active: bool = Field(..., description="Is webhook active")
    last_notification_at: datetime | None = Field(None, description="Last notification timestamp")
    last_notification_status: str | None = Field(None, description="Last notification status")
    
    # Delivery statistics
    total_notifications: int = Field(..., description="Total notifications")
    successful_notifications: int = Field(..., description="Successful notifications")
    failed_notifications: int = Field(..., description="Failed notifications")
    
    # Error tracking
    last_error: str | None = Field(None, description="Last error")
    last_error_at: datetime | None = Field(None, description="Last error timestamp")
    
    # Timestamps
    created_at: datetime = Field(..., description="Webhook creation timestamp")
    updated_at: datetime = Field(..., description="Webhook update timestamp")


class GoogleDriveWebhookUpdate(BaseModel):
    """Request schema for updating webhook."""
    is_active: bool | None = Field(None, description="Is webhook active")
    events: list[str] | None = Field(None, description="Events to monitor")


class GoogleDriveWebhookListResponse(BaseModel):
    """Response schema for listing webhooks."""
    webhooks: list[GoogleDriveWebhookResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of webhooks")


# =============================================================================
# Metrics Schemas
# =============================================================================


class GoogleDriveMetricsResponse(BaseModel):
    """Response schema for Google Drive metrics."""

    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID = Field(..., description="Metrics ID")
    org_id: uuid.UUID = Field(..., description="Organization ID")
    metric_date: datetime = Field(..., description="Metric date")
    metric_hour: int | None = Field(None, description="Metric hour")
    
    # Connection metrics
    active_connections: int = Field(..., description="Active connections")
    total_connections: int = Field(..., description="Total connections")
    
    # Drive metrics
    active_drives: int = Field(..., description="Active drives")
    total_drives: int = Field(..., description="Total drives")
    my_drive_count: int = Field(..., description="My Drive count")
    shared_drive_count: int = Field(..., description="Shared Drive count")
    
    # Folder metrics
    active_folders: int = Field(..., description="Active folders")
    total_folders: int = Field(..., description="Total folders")
    
    # Sync metrics
    syncs_completed: int = Field(..., description="Completed syncs")
    syncs_failed: int = Field(..., description="Failed syncs")
    syncs_cancelled: int = Field(..., description="Cancelled syncs")
    initial_syncs: int = Field(..., description="Initial syncs")
    incremental_syncs: int = Field(..., description="Incremental syncs")
    webhook_syncs: int = Field(..., description="Webhook syncs")
    
    # File metrics
    files_indexed: int = Field(..., description="Files indexed")
    files_failed: int = Field(..., description="Files failed")
    files_updated: int = Field(..., description="Files updated")
    
    # Performance metrics
    avg_sync_duration_seconds: int | None = Field(None, description="Average sync duration in seconds")
    avg_webhook_latency_ms: int | None = Field(None, description="Average webhook latency in ms")
    avg_download_latency_ms: int | None = Field(None, description="Average download latency in ms")
    
    # API usage
    api_calls_made: int = Field(..., description="API calls made")
    api_rate_limit_hits: int = Field(..., description="API rate limit hits")
    
    # Webhook metrics
    webhooks_received: int = Field(..., description="Webhooks received")
    webhooks_processed: int = Field(..., description="Webhooks processed")
    webhooks_failed: int = Field(..., description="Webhooks failed")
    
    # Content type breakdown
    content_type_stats: dict[str, int] = Field(default_factory=dict, description="Content type statistics")
    
    # Timestamps
    created_at: datetime = Field(..., description="Metrics creation timestamp")
    updated_at: datetime = Field(..., description="Metrics update timestamp")


class GoogleDriveMetricsListResponse(BaseModel):
    """Response schema for listing metrics."""
    metrics: list[GoogleDriveMetricsResponse] = Field(default_factory=list)
    total: int = Field(..., description="Total number of metrics records")


class GoogleDriveMetricsSummary(BaseModel):
    """Response schema for metrics summary."""
    # Connection summary
    total_connections: int = Field(..., description="Total connections")
    active_connections: int = Field(..., description="Active connections")
    
    # Drive summary
    total_drives: int = Field(..., description="Total drives")
    active_drives: int = Field(..., description="Active drives")
    
    # Folder summary
    total_folders: int = Field(..., description="Total folders")
    active_folders: int = Field(..., description="Active folders")
    
    # Current file inventory
    total_files: int = Field(..., description="Total synchronized files")
    bytes_synced: int = Field(..., description="Total bytes represented by synchronized files")
    last_sync_at: datetime | None = Field(None, description="Most recent successful file sync")

    # Sync summary (last 24 hours)
    syncs_completed_24h: int = Field(..., description="Syncs completed in last 24 hours")
    syncs_failed_24h: int = Field(..., description="Syncs failed in last 24 hours")
    
    # File summary (last 24 hours)
    files_indexed_24h: int = Field(..., description="Files indexed in last 24 hours")
    files_failed_24h: int = Field(..., description="Files failed in last 24 hours")
    
    # Performance summary (last 24 hours)
    avg_sync_duration_seconds_24h: float | None = Field(None, description="Average sync duration in last 24 hours")
    
    # API usage (last 24 hours)
    api_calls_made_24h: int = Field(..., description="API calls made in last 24 hours")
    
    # Webhook summary (last 24 hours)
    webhooks_received_24h: int = Field(..., description="Webhooks received in last 24 hours")
    webhooks_processed_24h: int = Field(..., description="Webhooks processed in last 24 hours")


# =============================================================================
# Error Schemas
# =============================================================================


class GoogleDriveErrorResponse(BaseModel):
    """Response schema for Google Drive errors."""
    error: str = Field(..., description="Error type")
    message: str = Field(..., description="Error message")
    details: dict[str, Any] | None = Field(None, description="Error details")
    timestamp: datetime = Field(..., description="Error timestamp")


class GoogleDriveValidationError(BaseModel):
    """Response schema for validation errors."""
    error: str = Field("validation_error", description="Error type")
    message: str = Field(..., description="Error message")
    validation_errors: dict[str, list[str]] = Field(default_factory=dict, description="Validation errors")
    timestamp: datetime = Field(..., description="Error timestamp")