"""GitHub metrics service.

Per Sprint 8 requirements for GitHub MCP Connector.
Implements monitoring and metrics tracking for GitHub integration.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.errors import NotFound, ValidationError
from docintel_api.kernel.log import get_logger
from docintel_api.modules.github.models import (
    GitHubConnection,
    GitHubMetrics,
    GitHubRepository,
    GitHubSyncHistory,
    GitHubWebhook,
)

logger = get_logger(__name__)


class GitHubMetricsService:
    """Service for GitHub metrics tracking."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize GitHub metrics service.
        
        Args:
            session: Database session
        """
        self.session = session
    
    async def collect_metrics(
        self,
        org_id: uuid.UUID,
        hour: datetime | None = None,
    ) -> GitHubMetrics:
        """Collect metrics for an organization for a specific hour.
        
        Args:
            org_id: Organization ID
            hour: Hour to collect metrics for (defaults to current hour)
            
        Returns:
            Metrics record
        """
        if hour is None:
            hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        
        # Get start and end of hour
        hour_start = hour
        hour_end = hour + timedelta(hours=1)
        
        # Count active connections
        active_connections_result = await self.session.execute(
            select(func.count(GitHubConnection.id))
            .where(
                GitHubConnection.org_id == org_id,
                GitHubConnection.status == "active",
            )
        )
        active_connections = active_connections_result.scalar() or 0
        
        # Count total connections
        total_connections_result = await self.session.execute(
            select(func.count(GitHubConnection.id))
            .where(GitHubConnection.org_id == org_id)
        )
        total_connections = total_connections_result.scalar() or 0
        
        # Count active repositories
        active_repositories_result = await self.session.execute(
            select(func.count(GitHubRepository.id))
            .where(
                GitHubRepository.org_id == org_id,
                GitHubRepository.is_active == True,
            )
        )
        active_repositories = active_repositories_result.scalar() or 0
        
        # Count total repositories
        total_repositories_result = await self.session.execute(
            select(func.count(GitHubRepository.id))
            .where(GitHubRepository.org_id == org_id)
        )
        total_repositories = total_repositories_result.scalar() or 0
        
        # Count syncs completed in this hour
        syncs_completed_result = await self.session.execute(
            select(func.count(GitHubSyncHistory.id))
            .where(
                GitHubSyncHistory.repository_id.in_(
                    select(GitHubRepository.id)
                    .where(GitHubRepository.org_id == org_id)
                ),
                GitHubSyncHistory.status == "success",
                GitHubSyncHistory.completed_at >= hour_start,
                GitHubSyncHistory.completed_at < hour_end,
            )
        )
        syncs_completed = syncs_completed_result.scalar() or 0
        
        # Count syncs failed in this hour
        syncs_failed_result = await self.session.execute(
            select(func.count(GitHubSyncHistory.id))
            .where(
                GitHubSyncHistory.repository_id.in_(
                    select(GitHubRepository.id)
                    .where(GitHubRepository.org_id == org_id)
                ),
                GitHubSyncHistory.status == "failed",
                GitHubSyncHistory.completed_at >= hour_start,
                GitHubSyncHistory.completed_at < hour_end,
            )
        )
        syncs_failed = syncs_failed_result.scalar() or 0
        
        # Count syncs cancelled in this hour
        syncs_cancelled_result = await self.session.execute(
            select(func.count(GitHubSyncHistory.id))
            .where(
                GitHubSyncHistory.repository_id.in_(
                    select(GitHubRepository.id)
                    .where(GitHubRepository.org_id == org_id)
                ),
                GitHubSyncHistory.status == "cancelled",
                GitHubSyncHistory.completed_at >= hour_start,
                GitHubSyncHistory.completed_at < hour_end,
            )
        )
        syncs_cancelled = syncs_cancelled_result.scalar() or 0
        
        # Count files indexed in this hour
        files_indexed_result = await self.session.execute(
            select(func.sum(GitHubSyncHistory.files_succeeded))
            .where(
                GitHubSyncHistory.repository_id.in_(
                    select(GitHubRepository.id)
                    .where(GitHubRepository.org_id == org_id)
                ),
                GitHubSyncHistory.status == "success",
                GitHubSyncHistory.completed_at >= hour_start,
                GitHubSyncHistory.completed_at < hour_end,
            )
        )
        files_indexed = files_indexed_result.scalar() or 0
        
        # Count files failed in this hour
        files_failed_result = await self.session.execute(
            select(func.sum(GitHubSyncHistory.files_failed))
            .where(
                GitHubSyncHistory.repository_id.in_(
                    select(GitHubRepository.id)
                    .where(GitHubRepository.org_id == org_id)
                ),
                GitHubSyncHistory.completed_at >= hour_start,
                GitHubSyncHistory.completed_at < hour_end,
            )
        )
        files_failed = files_failed_result.scalar() or 0
        
        # Calculate average sync duration
        avg_duration_result = await self.session.execute(
            select(func.avg(GitHubSyncHistory.duration_seconds))
            .where(
                GitHubSyncHistory.repository_id.in_(
                    select(GitHubRepository.id)
                    .where(GitHubRepository.org_id == org_id)
                ),
                GitHubSyncHistory.status == "success",
                GitHubSyncHistory.completed_at >= hour_start,
                GitHubSyncHistory.completed_at < hour_end,
            )
        )
        avg_sync_duration = avg_duration_result.scalar()
        
        # Count webhooks received in this hour
        webhooks_received_result = await self.session.execute(
            select(func.sum(GitHubWebhook.total_deliveries))
            .where(
                GitHubWebhook.repository_id.in_(
                    select(GitHubRepository.id)
                    .where(GitHubRepository.org_id == org_id)
                ),
                GitHubWebhook.last_delivery_at >= hour_start,
                GitHubWebhook.last_delivery_at < hour_end,
            )
        )
        webhooks_received = webhooks_received_result.scalar() or 0
        
        # Count webhooks processed successfully
        webhooks_processed_result = await self.session.execute(
            select(func.sum(GitHubWebhook.successful_deliveries))
            .where(
                GitHubWebhook.repository_id.in_(
                    select(GitHubRepository.id)
                    .where(GitHubRepository.org_id == org_id)
                ),
                GitHubWebhook.last_delivery_at >= hour_start,
                GitHubWebhook.last_delivery_at < hour_end,
            )
        )
        webhooks_processed = webhooks_processed_result.scalar() or 0
        
        # Count webhooks failed
        webhooks_failed = webhooks_received - webhooks_processed
        
        # Check if metrics already exist for this hour
        existing = await self.session.execute(
            select(GitHubMetrics).where(
                GitHubMetrics.org_id == org_id,
                GitHubMetrics.metric_date == hour_start.date(),
                GitHubMetrics.metric_hour == hour_start.hour,
            )
        )
        existing_metrics = existing.scalar_one_or_none()
        
        if existing_metrics:
            # Update existing metrics
            existing_metrics.active_connections = active_connections
            existing_metrics.total_connections = total_connections
            existing_metrics.active_repositories = active_repositories
            existing_metrics.total_repositories = total_repositories
            existing_metrics.syncs_completed = syncs_completed
            existing_metrics.syncs_failed = syncs_failed
            existing_metrics.syncs_cancelled = syncs_cancelled
            existing_metrics.files_indexed = files_indexed
            existing_metrics.files_failed = files_failed
            existing_metrics.avg_sync_duration_seconds = avg_sync_duration
            existing_metrics.webhooks_received = webhooks_received
            existing_metrics.webhooks_processed = webhooks_processed
            existing_metrics.webhooks_failed = webhooks_failed
            existing_metrics.updated_at = datetime.now(UTC)
            
            await self.session.flush()
            
            logger.info(
                f"Updated GitHub metrics for org {org_id} at {hour}",
                extra={
                    "org_id": str(org_id),
                    "metric_date": hour_start.date(),
                    "metric_hour": hour_start.hour
                }
            )
            
            return existing_metrics
        
        # Create new metrics
        metrics = GitHubMetrics(
            org_id=org_id,
            metric_date=hour_start.date(),
            metric_hour=hour_start.hour,
            active_connections=active_connections,
            total_connections=total_connections,
            active_repositories=active_repositories,
            total_repositories=total_repositories,
            syncs_completed=syncs_completed,
            syncs_failed=syncs_failed,
            syncs_cancelled=syncs_cancelled,
            files_indexed=files_indexed,
            files_failed=files_failed,
            avg_sync_duration_seconds=avg_sync_duration,
            webhooks_received=webhooks_received,
            webhooks_processed=webhooks_processed,
            webhooks_failed=webhooks_failed,
        )
        
        self.session.add(metrics)
        await self.session.flush()
        
        logger.info(
            f"Created GitHub metrics for org {org_id} at {hour}",
            extra={
                "org_id": str(org_id),
                "metric_date": hour_start.date(),
                "metric_hour": hour_start.hour,
                "syncs_completed": syncs_completed,
                "files_indexed": files_indexed
            }
        )
        
        return metrics
    
    async def get_metrics(
        self,
        org_id: uuid.UUID,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> list[GitHubMetrics]:
        """Get metrics for an organization within a date range.
        
        Args:
            org_id: Organization ID
            start_date: Start date (defaults to 7 days ago)
            end_date: End date (defaults to now)
            
        Returns:
            List of metrics records
        """
        if end_date is None:
            end_date = datetime.now(UTC)
        
        if start_date is None:
            start_date = end_date - timedelta(days=7)
        
        result = await self.session.execute(
            select(GitHubMetrics)
            .where(
                GitHubMetrics.org_id == org_id,
                GitHubMetrics.metric_date >= start_date.date(),
                GitHubMetrics.metric_date <= end_date.date(),
            )
            .order_by(GitHubMetrics.metric_date.desc(), GitHubMetrics.metric_hour.desc())
        )
        
        return list(result.scalars().all())
    
    async def get_aggregate_metrics(
        self,
        org_id: uuid.UUID,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
    ) -> dict[str, Any]:
        """Get aggregated metrics for an organization.
        
        Args:
            org_id: Organization ID
            start_date: Start date (defaults to 7 days ago)
            end_date: End date (defaults to now)
            
        Returns:
            Dictionary with aggregated metrics
        """
        metrics = await self.get_metrics(org_id, start_date, end_date)
        
        if not metrics:
            return {
                "total_connections": 0,
                "active_connections": 0,
                "total_repositories": 0,
                "active_repositories": 0,
                "total_syncs": 0,
                "successful_syncs": 0,
                "failed_syncs": 0,
                "total_files_indexed": 0,
                "total_files_failed": 0,
                "total_webhooks": 0,
                "successful_webhooks": 0,
                "failed_webhooks": 0,
                "avg_sync_duration_seconds": 0,
                "sync_success_rate": 0.0,
                "webhook_success_rate": 0.0,
            }
        
        # Aggregate metrics
        total_syncs = sum(m.syncs_completed for m in metrics)
        failed_syncs = sum(m.syncs_failed for m in metrics)
        successful_syncs = total_syncs  # syncs_completed already filters for success
        
        total_files_indexed = sum(m.files_indexed for m in metrics)
        total_files_failed = sum(m.files_failed for m in metrics)
        
        total_webhooks = sum(m.webhooks_received for m in metrics)
        successful_webhooks = sum(m.webhooks_processed for m in metrics)
        failed_webhooks = sum(m.webhooks_failed for m in metrics)
        
        # Calculate averages
        avg_durations = [m.avg_sync_duration_seconds for m in metrics if m.avg_sync_duration_seconds]
        avg_sync_duration = sum(avg_durations) / len(avg_durations) if avg_durations else 0
        
        # Calculate success rates
        total_syncs_with_failures = successful_syncs + failed_syncs
        sync_success_rate = (
            (successful_syncs / total_syncs_with_failures * 100)
            if total_syncs_with_failures > 0
            else 0.0
        )
        
        webhook_success_rate = (
            (successful_webhooks / total_webhooks * 100)
            if total_webhooks > 0
            else 0.0
        )
        
        # Get latest connection and repository counts
        latest_metrics = metrics[0] if metrics else None
        
        return {
            "total_connections": latest_metrics.total_connections if latest_metrics else 0,
            "active_connections": latest_metrics.active_connections if latest_metrics else 0,
            "total_repositories": latest_metrics.total_repositories if latest_metrics else 0,
            "active_repositories": latest_metrics.active_repositories if latest_metrics else 0,
            "total_syncs": successful_syncs + failed_syncs,
            "successful_syncs": successful_syncs,
            "failed_syncs": failed_syncs,
            "total_files_indexed": total_files_indexed,
            "total_files_failed": total_files_failed,
            "total_webhooks": total_webhooks,
            "successful_webhooks": successful_webhooks,
            "failed_webhooks": failed_webhooks,
            "avg_sync_duration_seconds": avg_sync_duration,
            "sync_success_rate": round(sync_success_rate, 2),
            "webhook_success_rate": round(webhook_success_rate, 2),
        }
    
    async def get_repository_metrics(
        self,
        repository_id: uuid.UUID,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Get metrics for a specific repository.
        
        Args:
            repository_id: Repository ID
            limit: Maximum number of sync records to analyze
            
        Returns:
            Dictionary with repository metrics
        """
        # Get repository
        result = await self.session.execute(
            select(GitHubRepository).where(GitHubRepository.id == repository_id)
        )
        repository = result.scalar_one_or_none()
        
        if not repository:
            raise NotFound(f"GitHub repository {repository_id} not found")
        
        # Get recent sync history
        sync_history_result = await self.session.execute(
            select(GitHubSyncHistory)
            .where(GitHubSyncHistory.repository_id == repository_id)
            .order_by(GitHubSyncHistory.created_at.desc())
            .limit(limit)
        )
        sync_history = list(sync_history_result.scalars().all())
        
        # Calculate metrics
        total_syncs = len(sync_history)
        successful_syncs = sum(1 for s in sync_history if s.status == "success")
        failed_syncs = sum(1 for s in sync_history if s.status == "failed")
        cancelled_syncs = sum(1 for s in sync_history if s.status == "cancelled")
        
        total_files_indexed = sum(s.files_succeeded for s in sync_history)
        total_files_failed = sum(s.files_failed for s in sync_history)
        
        # Calculate average duration
        completed_syncs = [s for s in sync_history if s.duration_seconds]
        avg_duration = (
            sum(s.duration_seconds for s in completed_syncs) / len(completed_syncs)
            if completed_syncs
            else 0
        )
        
        # Get content type stats
        content_type_stats = {}
        for sync in sync_history:
            for content_type, count in sync.content_stats.items():
                if content_type not in content_type_stats:
                    content_type_stats[content_type] = 0
                content_type_stats[content_type] += count
        
        # Calculate success rate
        sync_success_rate = (
            (successful_syncs / total_syncs * 100) if total_syncs > 0 else 0.0
        )
        
        return {
            "repository_id": str(repository_id),
            "repository_full_name": repository.repository_full_name,
            "total_syncs": total_syncs,
            "successful_syncs": successful_syncs,
            "failed_syncs": failed_syncs,
            "cancelled_syncs": cancelled_syncs,
            "sync_success_rate": round(sync_success_rate, 2),
            "total_files_indexed": total_files_indexed,
            "total_files_failed": total_files_failed,
            "avg_sync_duration_seconds": round(avg_duration, 2),
            "content_type_stats": content_type_stats,
            "last_sync_at": repository.last_sync_at,
            "last_successful_sync_at": repository.last_successful_sync_at,
            "next_sync_at": repository.next_sync_at,
        }
    
    async def record_api_call(
        self,
        org_id: uuid.UUID,
        rate_limit_hit: bool = False,
    ) -> None:
        """Record an API call for metrics tracking.
        
        Args:
            org_id: Organization ID
            rate_limit_hit: Whether this call hit a rate limit
        """
        # Get current hour
        hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        
        # Get or create metrics for this hour
        result = await self.session.execute(
            select(GitHubMetrics).where(
                GitHubMetrics.org_id == org_id,
                GitHubMetrics.metric_date == hour.date(),
                GitHubMetrics.metric_hour == hour.hour,
            )
        )
        metrics = result.scalar_one_or_none()
        
        if metrics:
            metrics.api_calls_made += 1
            if rate_limit_hit:
                metrics.api_rate_limit_hits += 1
            metrics.updated_at = datetime.now(UTC)
        else:
            # Create new metrics record
            metrics = GitHubMetrics(
                org_id=org_id,
                metric_date=hour.date(),
                metric_hour=hour.hour,
                api_calls_made=1,
                api_rate_limit_hits=1 if rate_limit_hit else 0,
            )
            self.session.add(metrics)
        
        await self.session.flush()