"""Google Drive metrics service.

Per Sprint 9 requirements for Google Drive MCP Connector.
Implements metrics collection and reporting for Google Drive integration.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.errors import NotFound
from docintel_api.kernel.log import get_logger
from docintel_api.modules.googledrive.models import (
    GoogleDrive,
    GoogleDriveConnection,
    GoogleDriveFolder,
    GoogleDriveFileSync,
    GoogleDriveMetrics,
    GoogleDriveSyncHistory,
)

logger = get_logger(__name__)


# =============================================================================
# Metrics Service
# =============================================================================


class GoogleDriveMetricsService:
    """Service for Google Drive metrics operations."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize Google Drive metrics service.
        
        Args:
            session: Database session
        """
        self.session = session
    
    async def collect_metrics(self, org_id: uuid.UUID) -> GoogleDriveMetrics:
        """Collect metrics for an organization.
        
        Args:
            org_id: Organization ID
            
        Returns:
            GoogleDriveMetrics object
        """
        now = datetime.now(UTC)
        current_hour = now.hour
        
        # Collect connection metrics
        active_connections = await self._count_active_connections(org_id)
        total_connections = await self._count_total_connections(org_id)
        
        # Collect drive metrics
        active_drives = await self._count_active_drives(org_id)
        total_drives = await self._count_total_drives(org_id)
        my_drive_count = await self._count_drive_type(org_id, "my_drive")
        shared_drive_count = await self._count_drive_type(org_id, "shared_drive")
        
        # Collect folder metrics
        active_folders = await self._count_active_folders(org_id)
        total_folders = await self._count_total_folders(org_id)
        
        # Collect sync metrics (last hour)
        syncs_completed = await self._count_syncs_by_status(org_id, "success", hours=1)
        syncs_failed = await self._count_syncs_by_status(org_id, "failed", hours=1)
        syncs_cancelled = await self._count_syncs_by_status(org_id, "cancelled", hours=1)
        
        initial_syncs = await self._count_syncs_by_type(org_id, "initial", hours=1)
        incremental_syncs = await self._count_syncs_by_type(org_id, "incremental", hours=1)
        webhook_syncs = await self._count_syncs_by_type(org_id, "webhook", hours=1)
        
        # Collect file metrics (last hour)
        files_indexed = await self._count_files_by_status(org_id, "success", hours=1)
        files_failed = await self._count_files_by_status(org_id, "failed", hours=1)
        files_updated = await self._count_files_updated(org_id, hours=1)
        
        # Collect performance metrics (last hour)
        avg_sync_duration = await self._get_avg_sync_duration(org_id, hours=1)
        
        # Collect API usage (placeholder - would need to track API calls)
        api_calls_made = 0
        api_rate_limit_hits = 0
        
        # Collect webhook metrics (placeholder - would need webhook service integration)
        webhooks_received = 0
        webhooks_processed = 0
        webhooks_failed = 0
        
        # Collect content type breakdown
        content_type_stats = await self._get_content_type_stats(org_id, hours=1)
        
        # Create metrics record
        metrics = GoogleDriveMetrics(
            org_id=org_id,
            metric_date=now,
            metric_hour=current_hour,
            active_connections=active_connections,
            total_connections=total_connections,
            active_drives=active_drives,
            total_drives=total_drives,
            my_drive_count=my_drive_count,
            shared_drive_count=shared_drive_count,
            active_folders=active_folders,
            total_folders=total_folders,
            syncs_completed=syncs_completed,
            syncs_failed=syncs_failed,
            syncs_cancelled=syncs_cancelled,
            initial_syncs=initial_syncs,
            incremental_syncs=incremental_syncs,
            webhook_syncs=webhook_syncs,
            files_indexed=files_indexed,
            files_failed=files_failed,
            files_updated=files_updated,
            avg_sync_duration_seconds=avg_sync_duration,
            avg_webhook_latency_ms=None,
            avg_download_latency_ms=None,
            api_calls_made=api_calls_made,
            api_rate_limit_hits=api_rate_limit_hits,
            webhooks_received=webhooks_received,
            webhooks_processed=webhooks_processed,
            webhooks_failed=webhooks_failed,
            content_type_stats=content_type_stats,
            created_at=now,
            updated_at=now,
        )
        
        self.session.add(metrics)
        await self.session.commit()
        await self.session.refresh(metrics)
        
        logger.info(f"Collected metrics for organization {org_id}")
        
        return metrics
    
    async def get_metrics_summary(
        self,
        org_id: uuid.UUID,
    ) -> dict[str, Any]:
        """Get metrics summary for an organization.
        
        Args:
            org_id: Organization ID
            
        Returns:
            Dictionary containing metrics summary
        """
        since = datetime.now(UTC) - timedelta(hours=24)

        # Inventory and 24-hour activity come from the canonical connector
        # tables. Snapshot rows are optional observability history and must not
        # be required for the read-only summary endpoint to be useful.
        total_files_result = await self.session.execute(
            select(func.count(GoogleDriveFileSync.id), func.coalesce(func.sum(GoogleDriveFileSync.file_size), 0))
            .join(GoogleDriveFolder, GoogleDriveFileSync.folder_id == GoogleDriveFolder.id)
            .join(GoogleDrive, GoogleDriveFolder.drive_id == GoogleDrive.id)
            .where(GoogleDrive.org_id == org_id)
        )
        total_files, bytes_synced = total_files_result.one()

        last_sync_result = await self.session.execute(
            select(func.max(GoogleDriveFileSync.last_successful_sync_at))
            .join(GoogleDriveFolder, GoogleDriveFileSync.folder_id == GoogleDriveFolder.id)
            .join(GoogleDrive, GoogleDriveFolder.drive_id == GoogleDrive.id)
            .where(GoogleDrive.org_id == org_id)
        )
        last_sync_at = last_sync_result.scalar_one_or_none()

        syncs_completed_24h = await self._count_syncs_by_status(
            org_id, "success", hours=24
        )
        syncs_failed_24h = await self._count_syncs_by_status(
            org_id, "failed", hours=24
        )
        files_indexed_24h = await self._count_files_by_status(
            org_id, "success", hours=24
        )
        files_failed_24h = await self._count_files_by_status(
            org_id, "failed", hours=24
        )
        avg_sync_duration_seconds_24h = await self._get_avg_sync_duration(
            org_id, hours=24
        )

        # These counters require explicit API/webhook instrumentation. Preserve
        # any recorded snapshot values without mutating state from this GET.
        snapshot_result = await self.session.execute(
            select(GoogleDriveMetrics).where(
                GoogleDriveMetrics.org_id == org_id,
                GoogleDriveMetrics.metric_date >= since,
            )
        )
        snapshots = list(snapshot_result.scalars().all())

        return {
            "total_connections": await self._count_total_connections(org_id),
            "active_connections": await self._count_active_connections(org_id),
            "total_drives": await self._count_total_drives(org_id),
            "active_drives": await self._count_active_drives(org_id),
            "total_folders": await self._count_total_folders(org_id),
            "active_folders": await self._count_active_folders(org_id),
            "total_files": int(total_files or 0),
            "bytes_synced": int(bytes_synced or 0),
            "last_sync_at": last_sync_at,
            "syncs_completed_24h": syncs_completed_24h,
            "syncs_failed_24h": syncs_failed_24h,
            "files_indexed_24h": files_indexed_24h,
            "files_failed_24h": files_failed_24h,
            "avg_sync_duration_seconds_24h": (
                float(avg_sync_duration_seconds_24h)
                if avg_sync_duration_seconds_24h is not None
                else None
            ),
            "api_calls_made_24h": sum(m.api_calls_made for m in snapshots),
            "webhooks_received_24h": sum(m.webhooks_received for m in snapshots),
            "webhooks_processed_24h": sum(m.webhooks_processed for m in snapshots),
        }

    
    async def get_metrics(
        self,
        org_id: uuid.UUID,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        limit: int = 50,
    ) -> list[GoogleDriveMetrics]:
        """Get metrics for an organization.
        
        Args:
            org_id: Organization ID
            start_date: Start date filter
            end_date: End date filter
            limit: Maximum number of records
            
        Returns:
            List of GoogleDriveMetrics objects
        """
        query = select(GoogleDriveMetrics).where(
            GoogleDriveMetrics.org_id == org_id,
        )
        
        if start_date:
            query = query.where(GoogleDriveMetrics.metric_date >= start_date)
        
        if end_date:
            query = query.where(GoogleDriveMetrics.metric_date <= end_date)
        
        query = query.order_by(GoogleDriveMetrics.metric_date.desc()).limit(limit)
        
        result = await self.session.execute(query)
        return list(result.scalars().all())
    
    async def track_api_call(
        self,
        org_id: uuid.UUID,
        endpoint: str,
        method: str,
        success: bool,
        rate_limited: bool = False,
    ) -> None:
        """Track an API call for metrics.
        
        Args:
            org_id: Organization ID
            endpoint: API endpoint
            method: HTTP method
            success: Whether the call was successful
            rate_limited: Whether the call was rate limited
        """
        # Deferred to v1.0.1 — requires a dedicated metrics table or
        # external sink; raises instead of silently dropping the metric so
        # callers can audit gaps.
        raise NotImplementedError(
            "API call tracking is scheduled for v1.0.1 — see RC2 issue "
            "`gdrive-metrics-collection`."
        )
    
    async def track_webhook_latency(
        self,
        org_id: uuid.UUID,
        webhook_id: uuid.UUID,
        latency_ms: int,
    ) -> None:
        """Track webhook processing latency.
        
        Args:
            org_id: Organization ID
            webhook_id: Webhook ID
            latency_ms: Latency in milliseconds
        """
        # Deferred to v1.0.1 — see RC2 issue `gdrive-metrics-collection`.
        raise NotImplementedError(
            "Webhook latency tracking is scheduled for v1.0.1."
        )
    
    async def track_download_latency(
        self,
        org_id: uuid.UUID,
        file_id: uuid.UUID,
        latency_ms: int,
    ) -> None:
        """Track file download latency.
        
        Args:
            org_id: Organization ID
            file_id: File ID
            latency_ms: Latency in milliseconds
        """
        # Deferred to v1.0.1 — see RC2 issue `gdrive-metrics-collection`.
        raise NotImplementedError(
            "Download latency tracking is scheduled for v1.0.1."
        )
    
    # =========================================================================
    # Private Helper Methods
    # =========================================================================
    
    async def _count_active_connections(self, org_id: uuid.UUID) -> int:
        """Count active connections for organization."""
        result = await self.session.execute(
            select(func.count(GoogleDriveConnection.id)).where(
                GoogleDriveConnection.org_id == org_id,
                GoogleDriveConnection.status == "active",
            )
        )
        return result.scalar() or 0
    
    async def _count_total_connections(self, org_id: uuid.UUID) -> int:
        """Count total connections for organization."""
        result = await self.session.execute(
            select(func.count(GoogleDriveConnection.id)).where(
                GoogleDriveConnection.org_id == org_id,
            )
        )
        return result.scalar() or 0
    
    async def _count_active_drives(self, org_id: uuid.UUID) -> int:
        """Count active drives for organization."""
        result = await self.session.execute(
            select(func.count(GoogleDrive.id)).where(
                GoogleDrive.org_id == org_id,
                GoogleDrive.is_active == True,
            )
        )
        return result.scalar() or 0
    
    async def _count_total_drives(self, org_id: uuid.UUID) -> int:
        """Count total drives for organization."""
        result = await self.session.execute(
            select(func.count(GoogleDrive.id)).where(
                GoogleDrive.org_id == org_id,
            )
        )
        return result.scalar() or 0
    
    async def _count_drive_type(self, org_id: uuid.UUID, drive_type: str) -> int:
        """Count drives of specific type for organization."""
        result = await self.session.execute(
            select(func.count(GoogleDrive.id)).where(
                GoogleDrive.org_id == org_id,
                GoogleDrive.drive_type == drive_type,
            )
        )
        return result.scalar() or 0
    
    async def _count_active_folders(self, org_id: uuid.UUID) -> int:
        """Count active folders for organization."""
        result = await self.session.execute(
            select(func.count(GoogleDriveFolder.id)).where(
                GoogleDriveFolder.org_id == org_id,
                GoogleDriveFolder.is_active == True,
            )
        )
        return result.scalar() or 0
    
    async def _count_total_folders(self, org_id: uuid.UUID) -> int:
        """Count total folders for organization."""
        result = await self.session.execute(
            select(func.count(GoogleDriveFolder.id)).where(
                GoogleDriveFolder.org_id == org_id,
            )
        )
        return result.scalar() or 0
    
    async def _count_syncs_by_status(
        self,
        org_id: uuid.UUID,
        status: str,
        hours: int,
    ) -> int:
        """Count sync operations by status in time range."""
        since = datetime.now(UTC) - timedelta(hours=hours)
        
        result = await self.session.execute(
            select(func.count(GoogleDriveSyncHistory.id))
            .join(GoogleDrive, GoogleDriveSyncHistory.drive_id == GoogleDrive.id)
            .where(
                GoogleDrive.org_id == org_id,
                GoogleDriveSyncHistory.status == status,
                GoogleDriveSyncHistory.created_at >= since,
            )
        )
        return result.scalar() or 0
    
    async def _count_syncs_by_type(
        self,
        org_id: uuid.UUID,
        sync_type: str,
        hours: int,
    ) -> int:
        """Count sync operations by type in time range."""
        since = datetime.now(UTC) - timedelta(hours=hours)
        
        result = await self.session.execute(
            select(func.count(GoogleDriveSyncHistory.id))
            .join(GoogleDrive, GoogleDriveSyncHistory.drive_id == GoogleDrive.id)
            .where(
                GoogleDrive.org_id == org_id,
                GoogleDriveSyncHistory.sync_type == sync_type,
                GoogleDriveSyncHistory.created_at >= since,
            )
        )
        return result.scalar() or 0
    
    async def _count_files_by_status(
        self,
        org_id: uuid.UUID,
        status: str,
        hours: int,
    ) -> int:
        """Count file sync operations by status in time range."""
        since = datetime.now(UTC) - timedelta(hours=hours)
        activity_column = (
            GoogleDriveFileSync.last_successful_sync_at
            if status == "success"
            else GoogleDriveFileSync.last_sync_error_at
        )

        result = await self.session.execute(
            select(func.count(GoogleDriveFileSync.id))
            .join(GoogleDriveFolder, GoogleDriveFileSync.folder_id == GoogleDriveFolder.id)
            .join(GoogleDrive, GoogleDriveFolder.drive_id == GoogleDrive.id)
            .where(
                GoogleDrive.org_id == org_id,
                GoogleDriveFileSync.sync_status == status,
                activity_column >= since,
            )
        )
        return result.scalar() or 0
    
    async def _count_files_updated(
        self,
        org_id: uuid.UUID,
        hours: int,
    ) -> int:
        """Count files updated in time range."""
        since = datetime.now(UTC) - timedelta(hours=hours)
        
        result = await self.session.execute(
            select(func.count(GoogleDriveFileSync.id))
            .join(GoogleDriveFolder, GoogleDriveFileSync.folder_id == GoogleDriveFolder.id)
            .join(GoogleDrive, GoogleDriveFolder.drive_id == GoogleDrive.id)
            .where(
                GoogleDrive.org_id == org_id,
                GoogleDriveFileSync.google_version_id.isnot(None),
                GoogleDriveFileSync.last_successful_sync_at >= since,
            )
        )
        return result.scalar() or 0
    
    async def _get_avg_sync_duration(
        self,
        org_id: uuid.UUID,
        hours: int,
    ) -> int | None:
        """Get average sync duration in time range."""
        since = datetime.now(UTC) - timedelta(hours=hours)
        
        result = await self.session.execute(
            select(func.avg(GoogleDriveSyncHistory.duration_seconds))
            .join(GoogleDrive, GoogleDriveSyncHistory.drive_id == GoogleDrive.id)
            .where(
                GoogleDrive.org_id == org_id,
                GoogleDriveSyncHistory.status == "success",
                GoogleDriveSyncHistory.duration_seconds.isnot(None),
                GoogleDriveSyncHistory.created_at >= since,
            )
        )
        avg_duration = result.scalar()
        return int(avg_duration) if avg_duration else None
    
    async def _get_content_type_stats(
        self,
        org_id: uuid.UUID,
        hours: int,
    ) -> dict[str, int]:
        """Get content type statistics in time range."""
        since = datetime.now(UTC) - timedelta(hours=hours)
        
        result = await self.session.execute(
            select(GoogleDriveFileSync.file_type, func.count(GoogleDriveFileSync.id))
            .join(GoogleDriveFolder, GoogleDriveFileSync.folder_id == GoogleDriveFolder.id)
            .join(GoogleDrive, GoogleDriveFolder.drive_id == GoogleDrive.id)
            .where(
                GoogleDrive.org_id == org_id,
                GoogleDriveFileSync.sync_status == "success",
                GoogleDriveFileSync.last_successful_sync_at >= since,
            )
            .group_by(GoogleDriveFileSync.file_type)
        )
        
        content_stats = defaultdict(int)
        for file_type, count in result.all():
            content_stats[file_type] = count
        
        return dict(content_stats)