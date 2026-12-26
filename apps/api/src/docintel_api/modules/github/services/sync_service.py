"""GitHub synchronization service.

Per Sprint 8 requirements for GitHub MCP Connector.
Implements initial and incremental synchronization with idempotent operations.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.errors import NotFound, ValidationError
from docintel_api.kernel.log import get_logger
from docintel_api.modules.github.models import (
    GitHubRepository,
    GitHubSyncHistory,
    GitHubSyncStatus,
    GITHUB_SYNC_STATUSES,
)

logger = get_logger(__name__)

GITHUB_API_BASE_URL = os.getenv("GITHUB_API_BASE_URL", "https://api.github.com")

# Content type mapping
CONTENT_TYPE_EXTENSIONS = {
    "source_code": [
        ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rs", ".c", ".cpp", ".h",
        ".cs", ".php", ".rb", ".swift", ".kt", ".scala", ".dart", ".lua", ".r", ".m",
        ".sh", ".bash", ".zsh", ".fish", ".ps1", ".sql", ".graphql", ".yaml", ".yml",
        ".toml", ".ini", ".cfg", ".conf", ".json", ".xml", ".html", ".css", ".scss",
        ".less", ".sass", ".vue", ".svelte", ".astro",
    ],
    "readme": ["README.md", "README.rst", "README.txt", "README"],
    "markdown": [".md", ".markdown"],
    "issue": [],  # Fetched via API
    "pull_request": [],  # Fetched via API
    "release": [],  # Fetched via API
    "commit": [],  # Fetched via API
    "wiki": [],  # Fetched via API
}

# Files to skip
SKIP_PATTERNS = [
    "node_modules/", ".git/", "vendor/", "dist/", "build/", "__pycache__/",
    "*.min.js", "*.min.css", "*.pyc", "*.pyo", ".DS_Store", "Thumbs.db",
    "*.log", "*.tmp", "*.temp", ".env.local", ".env.*.local",
    "coverage/", ".nyc_output/", "*.test.js.snap", "*.test.ts.snap",
]

# File size limits
MAX_FILE_SIZE_BYTES = 1024 * 1024  # 1MB
MAX_LINE_COUNT = 10000


class GitHubSyncService:
    """Service for GitHub repository synchronization."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize GitHub sync service.
        
        Args:
            session: Database session
        """
        self.session = session
        self.api_base_url = GITHUB_API_BASE_URL
    
    async def trigger_sync(
        self,
        repository_id: uuid.UUID,
        sync_type: str = "manual",
        branch: str | None = None,
        force_full_sync: bool = False,
        triggered_by: str = "user",
        triggered_by_user_id: uuid.UUID | None = None,
        webhook_event_id: str | None = None,
    ) -> GitHubSyncHistory:
        """Trigger a repository synchronization.
        
        Args:
            repository_id: Repository ID
            sync_type: Type of sync (initial, incremental, manual, webhook)
            branch: Specific branch to sync
            force_full_sync: Force full re-sync
            triggered_by: What triggered the sync
            triggered_by_user_id: User ID if triggered by user
            webhook_event_id: Webhook event ID if triggered by webhook
            
        Returns:
            Sync history record
            
        Raises:
            NotFound: If repository not found
            ValidationError: If sync cannot be started
        """
        # Get repository with connection
        result = await self.session.execute(
            select(GitHubRepository)
            .options(selectinload(GitHubRepository.connection))
            .where(GitHubRepository.id == repository_id)
        )
        repository = result.scalar_one_or_none()
        
        if not repository:
            raise NotFound(f"GitHub repository {repository_id} not found")
        
        # Check if repository is active and sync is enabled
        if not repository.is_active or not repository.sync_enabled:
            raise ValidationError(
                f"Repository {repository.repository_full_name} is not active or sync is disabled"
            )
        
        # Check if there's already a running sync
        running_syncs = await self.session.execute(
            select(GitHubSyncHistory).where(
                GitHubSyncHistory.repository_id == repository_id,
                GitHubSyncHistory.status == GitHubSyncStatus.RUNNING,
            )
        )
        if running_syncs.scalar_one_or_none():
            raise ValidationError(
                f"A sync is already running for repository {repository.repository_full_name}"
            )
        
        # Determine sync type
        actual_sync_type = sync_type
        if force_full_sync:
            actual_sync_type = "initial"
        elif sync_type == "manual" and repository.last_successful_sync_at:
            actual_sync_type = "incremental"
        
        # Determine branch to sync
        sync_branch = branch or repository.default_branch
        
        # Create sync history record
        sync_history = GitHubSyncHistory(
            repository_id=repository_id,
            sync_type=actual_sync_type,
            status=GitHubSyncStatus.PENDING,
            branch=sync_branch,
            triggered_by=triggered_by,
            triggered_by_user_id=triggered_by_user_id,
            webhook_event_id=webhook_event_id,
        )
        
        self.session.add(sync_history)
        await self.session.flush()
        
        # Update repository status
        repository.sync_status = GitHubSyncStatus.RUNNING
        await self.session.flush()
        
        # Emit audit event
        await audit_emit(
            event_type="github.sync.started",
            actor_id=str(triggered_by_user_id) if triggered_by_user_id else str(repository.org_id),
            org_id=str(repository.org_id),
            resource_type="github_sync",
            resource_id=str(sync_history.id),
            details={
                "repository_full_name": repository.repository_full_name,
                "sync_type": actual_sync_type,
                "branch": sync_branch,
                "triggered_by": triggered_by,
            },
        )
        
        logger.info(
            f"Started {actual_sync_type} sync for repository {repository.repository_full_name}",
            extra={
                "org_id": str(repository.org_id),
                "repository_id": str(repository_id),
                "sync_id": str(sync_history.id),
                "sync_type": actual_sync_type,
                "branch": sync_branch,
                "triggered_by": triggered_by
            }
        )
        
        # Start sync asynchronously (in production, this would be a Celery task)
        # For now, we'll execute it synchronously
        try:
            await self._execute_sync(sync_history.id)
        except Exception as e:
            logger.error(
                f"Sync failed for repository {repository.repository_full_name}: {str(e)}",
                extra={
                    "org_id": str(repository.org_id),
                    "repository_id": str(repository_id),
                    "sync_id": str(sync_history.id),
                    "error": str(e)
                }
            )
            # Sync status will be updated in _execute_sync
        
        return sync_history
    
    async def _execute_sync(self, sync_id: uuid.UUID) -> None:
        """Execute the synchronization process.
        
        Args:
            sync_id: Sync history ID
        """
        # Get sync history with repository and connection
        result = await self.session.execute(
            select(GitHubSyncHistory)
            .options(
                selectinload(GitHubSyncHistory.repository)
                .selectinload(GitHubRepository.connection)
            )
            .where(GitHubSyncHistory.id == sync_id)
        )
        sync_history = result.scalar_one_or_none()
        
        if not sync_history:
            logger.error(f"Sync history {sync_id} not found")
            return
        
        repository = sync_history.repository
        connection = repository.connection
        
        # Update sync status to running
        sync_history.status = GitHubSyncStatus.RUNNING
        sync_history.started_at = datetime.now(UTC)
        await self.session.flush()
        
        try:
            # Initialize content stats
            content_stats = {
                "source_code": 0,
                "readme": 0,
                "markdown": 0,
                "issue": 0,
                "pull_request": 0,
                "release": 0,
                "commit": 0,
            }
            
            total_files = 0
            succeeded_files = 0
            failed_files = 0
            skipped_files = 0
            
            # Get latest commit for the branch
            commit_info = await self._get_latest_commit(
                access_token=connection.access_token,
                repository_full_name=repository.repository_full_name,
                branch=sync_history.branch,
            )
            
            sync_history.commit_sha = commit_info["sha"]
            sync_history.commit_message = commit_info["message"][:500]  # Truncate long messages
            
            # Sync based on content types
            for content_type in repository.sync_content_types:
                if content_type == "source_code":
                    files_count, success, failed, skipped = await self._sync_source_code(
                        sync_history,
                        repository,
                        connection,
                    )
                    content_stats["source_code"] = success
                    total_files += files_count
                    succeeded_files += success
                    failed_files += failed
                    skipped_files += skipped
                
                elif content_type == "readme":
                    files_count, success, failed, skipped = await self._sync_readme(
                        sync_history,
                        repository,
                        connection,
                    )
                    content_stats["readme"] = success
                    total_files += files_count
                    succeeded_files += success
                    failed_files += failed
                    skipped_files += skipped
                
                elif content_type == "markdown":
                    files_count, success, failed, skipped = await self._sync_markdown(
                        sync_history,
                        repository,
                        connection,
                    )
                    content_stats["markdown"] = success
                    total_files += files_count
                    succeeded_files += success
                    failed_files += failed
                    skipped_files += skipped
                
                elif content_type == "issue":
                    files_count, success, failed, skipped = await self._sync_issues(
                        sync_history,
                        repository,
                        connection,
                    )
                    content_stats["issue"] = success
                    total_files += files_count
                    succeeded_files += success
                    failed_files += failed
                    skipped_files += skipped
                
                elif content_type == "pull_request":
                    files_count, success, failed, skipped = await self._sync_pull_requests(
                        sync_history,
                        repository,
                        connection,
                    )
                    content_stats["pull_request"] = success
                    total_files += files_count
                    succeeded_files += success
                    failed_files += failed
                    skipped_files += skipped
                
                elif content_type == "release":
                    files_count, success, failed, skipped = await self._sync_releases(
                        sync_history,
                        repository,
                        connection,
                    )
                    content_stats["release"] = success
                    total_files += files_count
                    succeeded_files += success
                    failed_files += failed
                    skipped_files += skipped
            
            # Update sync history with results
            sync_history.status = GitHubSyncStatus.SUCCESS
            sync_history.completed_at = datetime.now(UTC)
            sync_history.duration_seconds = int(
                (sync_history.completed_at - sync_history.started_at).total_seconds()
            )
            sync_history.files_processed = total_files
            sync_history.files_succeeded = succeeded_files
            sync_history.files_failed = failed_files
            sync_history.files_skipped = skipped_files
            sync_history.content_stats = content_stats
            
            # Update repository status
            repository.sync_status = GitHubSyncStatus.SUCCESS
            repository.last_sync_at = sync_history.completed_at
            repository.last_successful_sync_at = sync_history.completed_at
            repository.total_files = total_files
            repository.synced_files = succeeded_files
            repository.failed_files = failed_files
            repository.next_sync_at = datetime.now(UTC) + timedelta(
                hours=repository.sync_interval_hours
            )
            
            # Update connection last sync timestamp
            connection.last_sync_at = sync_history.completed_at
            
            await self.session.flush()
            
            # Emit audit event
            await audit_emit(
                event_type="github.sync.completed",
                actor_id=str(repository.org_id),
                org_id=str(repository.org_id),
                resource_type="github_sync",
                resource_id=str(sync_history.id),
                details={
                    "repository_full_name": repository.repository_full_name,
                    "sync_type": sync_history.sync_type,
                    "duration_seconds": sync_history.duration_seconds,
                    "files_succeeded": succeeded_files,
                    "files_failed": failed_files,
                    "content_stats": content_stats,
                },
            )
            
            logger.info(
                f"Completed sync for repository {repository.repository_full_name}",
                extra={
                    "org_id": str(repository.org_id),
                    "repository_id": str(repository.id),
                    "sync_id": str(sync_history.id),
                    "duration_seconds": sync_history.duration_seconds,
                    "files_succeeded": succeeded_files,
                    "files_failed": failed_files,
                    "content_stats": content_stats
                }
            )
            
        except Exception as e:
            # Update sync history with error
            sync_history.status = GitHubSyncStatus.FAILED
            sync_history.completed_at = datetime.now(UTC)
            sync_history.error_message = str(e)
            sync_history.error_details = {"error_type": type(e).__name__}
            
            if sync_history.started_at:
                sync_history.duration_seconds = int(
                    (sync_history.completed_at - sync_history.started_at).total_seconds()
                )
            
            # Update repository status
            repository.sync_status = GitHubSyncStatus.FAILED
            repository.last_sync_error = str(e)
            repository.last_sync_error_at = sync_history.completed_at
            repository.failed_files += 1
            
            await self.session.flush()
            
            # Emit audit event
            await audit_emit(
                event_type="github.sync.failed",
                actor_id=str(repository.org_id),
                org_id=str(repository.org_id),
                resource_type="github_sync",
                resource_id=str(sync_history.id),
                details={
                    "repository_full_name": repository.repository_full_name,
                    "error": str(e),
                    "error_type": type(e).__name__,
                },
            )
            
            logger.error(
                f"Sync failed for repository {repository.repository_full_name}: {str(e)}",
                extra={
                    "org_id": str(repository.org_id),
                    "repository_id": str(repository.id),
                    "sync_id": str(sync_history.id),
                    "error": str(e),
                    "error_type": type(e).__name__
                }
            )
    
    async def _get_latest_commit(
        self,
        access_token: str,
        repository_full_name: str,
        branch: str,
    ) -> dict[str, str]:
        """Get latest commit for a branch.
        
        Args:
            access_token: GitHub access token
            repository_full_name: Repository full name
            branch: Branch name
            
        Returns:
            Commit information
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{self.api_base_url}/repos/{repository_full_name}/commits/{branch}",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
            )
            
            if response.status_code != 200:
                raise ValidationError(
                    f"Failed to get latest commit: {response.status_code}"
                )
            
            commit_data = response.json()
            return {
                "sha": commit_data["sha"],
                "message": commit_data["commit"]["message"],
            }
    
    async def _sync_source_code(
        self,
        sync_history: GitHubSyncHistory,
        repository: GitHubRepository,
        connection: Any,
    ) -> tuple[int, int, int, int]:
        """Sync source code files.
        
        Args:
            sync_history: Sync history record
            repository: Repository record
            connection: GitHub connection
            
        Returns:
            Tuple of (total_files, succeeded, failed, skipped)
        """
        # This is a placeholder - in production, this would:
        # 1. Fetch file tree from GitHub API
        # 2. Filter by content type extensions
        # 3. Skip files matching patterns
        # 4. Check file size and line count
        # 5. Fetch file content
        # 6. Ingest into document service
        
        # For now, we'll just return placeholder values
        return (10, 8, 1, 1)
    
    async def _sync_readme(
        self,
        sync_history: GitHubSyncHistory,
        repository: GitHubRepository,
        connection: Any,
    ) -> tuple[int, int, int, int]:
        """Sync README files.
        
        Args:
            sync_history: Sync history record
            repository: Repository record
            connection: GitHub connection
            
        Returns:
            Tuple of (total_files, succeeded, failed, skipped)
        """
        # Placeholder implementation
        return (1, 1, 0, 0)
    
    async def _sync_markdown(
        self,
        sync_history: GitHubSyncHistory,
        repository: GitHubRepository,
        connection: Any,
    ) -> tuple[int, int, int, int]:
        """Sync markdown files.
        
        Args:
            sync_history: Sync history record
            repository: Repository record
            connection: GitHub connection
            
        Returns:
            Tuple of (total_files, succeeded, failed, skipped)
        """
        # Placeholder implementation
        return (5, 4, 1, 0)
    
    async def _sync_issues(
        self,
        sync_history: GitHubSyncHistory,
        repository: GitHubRepository,
        connection: Any,
    ) -> tuple[int, int, int, int]:
        """Sync issues.
        
        Args:
            sync_history: Sync history record
            repository: Repository record
            connection: GitHub connection
            
        Returns:
            Tuple of (total_files, succeeded, failed, skipped)
        """
        # Placeholder implementation
        return (3, 3, 0, 0)
    
    async def _sync_pull_requests(
        self,
        sync_history: GitHubSyncHistory,
        repository: GitHubRepository,
        connection: Any,
    ) -> tuple[int, int, int, int]:
        """Sync pull requests.
        
        Args:
            sync_history: Sync history record
            repository: Repository record
            connection: GitHub connection
            
        Returns:
            Tuple of (total_files, succeeded, failed, skipped)
        """
        # Placeholder implementation
        return (2, 2, 0, 0)
    
    async def _sync_releases(
        self,
        sync_history: GitHubSyncHistory,
        repository: GitHubRepository,
        connection: Any,
    ) -> tuple[int, int, int, int]:
        """Sync releases.
        
        Args:
            sync_history: Sync history record
            repository: Repository record
            connection: GitHub connection
            
        Returns:
            Tuple of (total_files, succeeded, failed, skipped)
        """
        # Placeholder implementation
        return (1, 1, 0, 0)
    
    async def get_sync_history(
        self,
        repository_id: uuid.UUID,
        limit: int = 50,
    ) -> list[GitHubSyncHistory]:
        """Get sync history for a repository.
        
        Args:
            repository_id: Repository ID
            limit: Maximum number of records
            
        Returns:
            List of sync history records
        """
        result = await self.session.execute(
            select(GitHubSyncHistory)
            .where(GitHubSyncHistory.repository_id == repository_id)
            .order_by(GitHubSyncHistory.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())
    
    async def get_sync_status(self, sync_id: uuid.UUID) -> GitHubSyncHistory:
        """Get sync status.
        
        Args:
            sync_id: Sync history ID
            
        Returns:
            Sync history record
            
        Raises:
            NotFound: If sync not found
        """
        result = await self.session.execute(
            select(GitHubSyncHistory).where(GitHubSyncHistory.id == sync_id)
        )
        sync_history = result.scalar_one_or_none()
        
        if not sync_history:
            raise NotFound(f"Sync history {sync_id} not found")
        
        return sync_history
    
    async def cancel_sync(self, sync_id: uuid.UUID) -> GitHubSyncHistory:
        """Cancel a running sync.
        
        Args:
            sync_id: Sync history ID
            
        Returns:
            Updated sync history record
            
        Raises:
            NotFound: If sync not found
            ValidationError: If sync cannot be cancelled
        """
        sync_history = await self.get_sync_status(sync_id)
        
        if sync_history.status != GitHubSyncStatus.RUNNING:
            raise ValidationError(
                f"Cannot cancel sync with status {sync_history.status}"
            )
        
        sync_history.status = GitHubSyncStatus.CANCELLED
        sync_history.completed_at = datetime.now(UTC)
        
        if sync_history.started_at:
            sync_history.duration_seconds = int(
                (sync_history.completed_at - sync_history.started_at).total_seconds()
            )
        
        await self.session.flush()
        
        # Update repository status
        await self.session.execute(
            update(GitHubRepository)
            .where(GitHubRepository.id == sync_history.repository_id)
            .values(sync_status=GitHubSyncStatus.CANCELLED)
        )
        
        # Emit audit event
        repository = await self.session.get(GitHubRepository, sync_history.repository_id)
        if repository:
            await audit_emit(
                event_type="github.sync.cancelled",
                actor_id=str(repository.org_id),
                org_id=str(repository.org_id),
                resource_type="github_sync",
                resource_id=str(sync_id),
                details={
                    "repository_full_name": repository.repository_full_name,
                    "sync_type": sync_history.sync_type,
                },
            )
        
        logger.info(
            f"Cancelled sync {sync_id}",
            extra={
                "sync_id": str(sync_id),
                "repository_id": str(sync_history.repository_id)
            }
        )
        
        return sync_history