"""GitHub repository discovery service.

Per Sprint 8 requirements for GitHub MCP Connector.
Implements repository discovery, metadata fetching, and permission validation.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.errors import NotFound, PermissionDenied, ValidationError
from docintel_api.kernel.log import get_logger
from docintel_api.modules.github.models import GitHubConnection, GitHubRepository
from docintel_api.modules.github.services.oauth_service import GitHubOAuthService

logger = get_logger(__name__)

GITHUB_API_BASE_URL = os.getenv("GITHUB_API_BASE_URL", "https://api.github.com")


class GitHubRepositoryService:
    """Service for GitHub repository operations."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize GitHub repository service.
        
        Args:
            session: Database session
        """
        self.session = session
        self.oauth_service = GitHubOAuthService(session)
        self.api_base_url = GITHUB_API_BASE_URL
    
    async def discover_repositories(
        self,
        connection_id: uuid.UUID,
        visibility: str = "all",
        sort: str = "updated",
        per_page: int = 100,
        page: int = 1,
    ) -> list[dict[str, Any]]:
        """Discover repositories accessible via the connection.
        
        Args:
            connection_id: GitHub connection ID
            visibility: Repository visibility (all, public, private)
            sort: Sort order (created, updated, pushed, full_name)
            per_page: Results per page
            page: Page number
            
        Returns:
            List of repository information dictionaries
            
        Raises:
            NotFound: If connection not found
            ValidationError: If API request fails
        """
        connection = await self.oauth_service.get_connection(connection_id)
        
        # Validate scopes
        await self.oauth_service.validate_scopes(connection)
        
        # Update last used timestamp
        connection.last_used_at = datetime.now(UTC)
        await self.session.flush()
        
        # Fetch repositories from GitHub API
        repositories = await self._fetch_repositories(
            access_token=connection.access_token,
            visibility=visibility,
            sort=sort,
            per_page=per_page,
            page=page,
        )
        
        logger.info(
            f"Discovered {len(repositories)} repositories for connection {connection_id}",
            extra={
                "org_id": str(connection.org_id),
                "connection_id": str(connection_id),
                "github_username": connection.github_username,
                "repository_count": len(repositories)
            }
        )
        
        return repositories
    
    async def get_repository_branches(
        self,
        connection_id: uuid.UUID,
        repository_full_name: str,
    ) -> list[dict[str, Any]]:
        """Get branches for a repository.
        
        Args:
            connection_id: GitHub connection ID
            repository_full_name: Repository full name (owner/repo)
            
        Returns:
            List of branch information dictionaries
            
        Raises:
            NotFound: If connection not found
            ValidationError: If API request fails
        """
        connection = await self.oauth_service.get_connection(connection_id)
        
        # Validate scopes
        await self.oauth_service.validate_scopes(connection)
        
        # Update last used timestamp
        connection.last_used_at = datetime.now(UTC)
        await self.session.flush()
        
        # Fetch branches from GitHub API
        branches = await self._fetch_branches(
            access_token=connection.access_token,
            repository_full_name=repository_full_name,
        )
        
        logger.info(
            f"Fetched {len(branches)} branches for {repository_full_name}",
            extra={
                "org_id": str(connection.org_id),
                "connection_id": str(connection_id),
                "repository_full_name": repository_full_name,
                "branch_count": len(branches)
            }
        )
        
        return branches
    
    async def add_repository(
        self,
        connection_id: uuid.UUID,
        github_repository_id: int,
        repository_name: str,
        repository_full_name: str,
        repository_url: str,
        default_branch: str = "main",
        sync_branches: list[str] | None = None,
        sync_content_types: list[str] | None = None,
        sync_interval_hours: int = 24,
        webhook_enabled: bool = True,
    ) -> GitHubRepository:
        """Add a repository for synchronization.
        
        Args:
            connection_id: GitHub connection ID
            github_repository_id: GitHub repository ID
            repository_name: Repository name
            repository_full_name: Repository full name
            repository_url: Repository URL
            default_branch: Default branch name
            sync_branches: Branches to synchronize
            sync_content_types: Content types to sync
            sync_interval_hours: Sync interval in hours
            webhook_enabled: Enable webhook
            
        Returns:
            Created repository
            
        Raises:
            NotFound: If connection not found
            Conflict: If repository already exists
            ValidationError: If validation fails
        """
        connection = await self.oauth_service.get_connection(connection_id)
        
        # Check if repository already exists
        existing = await self.session.execute(
            select(GitHubRepository).where(
                GitHubRepository.github_repository_id == github_repository_id,
                GitHubRepository.org_id == connection.org_id,
            )
        )
        existing_repo = existing.scalar_one_or_none()
        
        if existing_repo:
            raise Conflict(
                f"Repository {repository_full_name} is already connected"
            )
        
        # Validate permissions
        has_permission = await self._validate_repository_permissions(
            access_token=connection.access_token,
            repository_full_name=repository_full_name,
        )
        
        if not has_permission:
            raise PermissionDenied(
                f"Insufficient permissions for repository {repository_full_name}"
            )
        
        # Set defaults
        if sync_branches is None:
            sync_branches = [default_branch]
        
        if sync_content_types is None:
            sync_content_types = [
                "source_code",
                "readme",
                "markdown",
                "issue",
                "pull_request",
                "release",
            ]
        
        # Fetch repository metadata
        repo_metadata = await self._fetch_repository_metadata(
            access_token=connection.access_token,
            repository_full_name=repository_full_name,
        )
        
        # Create repository
        repository = GitHubRepository(
            org_id=connection.org_id,
            connection_id=connection_id,
            github_repository_id=github_repository_id,
            repository_name=repository_name,
            repository_full_name=repository_full_name,
            repository_url=repository_url,
            default_branch=default_branch,
            sync_branches=sync_branches,
            sync_content_types=sync_content_types,
            sync_interval_hours=sync_interval_hours,
            webhook_enabled=webhook_enabled,
            description=repo_metadata.get("description"),
            language=repo_metadata.get("language"),
            stargazers_count=repo_metadata.get("stargazers_count", 0),
            forks_count=repo_metadata.get("forks_count", 0),
            open_issues_count=repo_metadata.get("open_issues_count", 0),
            is_private=repo_metadata.get("private", False),
        )
        
        self.session.add(repository)
        await self.session.flush()
        
        # Update connection last sync timestamp
        connection.last_sync_at = datetime.now(UTC)
        await self.session.flush()
        
        # Emit audit event
        await audit_emit(
            event_type="github.repository.added",
            actor_id=str(connection.org_id),
            org_id=str(connection.org_id),
            resource_type="github_repository",
            resource_id=str(repository.id),
            details={
                "repository_full_name": repository_full_name,
                "github_repository_id": github_repository_id,
                "sync_branches": sync_branches,
                "sync_content_types": sync_content_types,
            },
        )
        
        logger.info(
            f"Added repository {repository_full_name} for connection {connection_id}",
            extra={
                "org_id": str(connection.org_id),
                "connection_id": str(connection_id),
                "repository_id": str(repository.id),
                "repository_full_name": repository_full_name,
                "github_repository_id": github_repository_id
            }
        )
        
        return repository
    
    async def get_repository(self, repository_id: uuid.UUID) -> GitHubRepository:
        """Get a repository by ID.
        
        Args:
            repository_id: Repository ID
            
        Returns:
            Repository
            
        Raises:
            NotFound: If repository not found
        """
        result = await self.session.execute(
            select(GitHubRepository).where(GitHubRepository.id == repository_id)
        )
        repository = result.scalar_one_or_none()
        
        if not repository:
            raise NotFound(f"GitHub repository {repository_id} not found")
        
        return repository
    
    async def list_repositories(
        self,
        connection_id: uuid.UUID | None = None,
        org_id: uuid.UUID | None = None,
        is_active: bool | None = None,
        sync_enabled: bool | None = None,
    ) -> list[GitHubRepository]:
        """List repositories with optional filters.
        
        Args:
            connection_id: Filter by connection ID
            org_id: Filter by organization ID
            is_active: Filter by active status
            sync_enabled: Filter by sync enabled status
            
        Returns:
            List of repositories
        """
        query = select(GitHubRepository)
        
        if connection_id:
            query = query.where(GitHubRepository.connection_id == connection_id)
        
        if org_id:
            query = query.where(GitHubRepository.org_id == org_id)
        
        if is_active is not None:
            query = query.where(GitHubRepository.is_active == is_active)
        
        if sync_enabled is not None:
            query = query.where(GitHubRepository.sync_enabled == sync_enabled)
        
        query = query.order_by(GitHubRepository.created_at.desc())
        
        result = await self.session.execute(query)
        return list(result.scalars().all())
    
    async def update_repository(
        self,
        repository_id: uuid.UUID,
        sync_enabled: bool | None = None,
        auto_sync_enabled: bool | None = None,
        sync_branches: list[str] | None = None,
        sync_content_types: list[str] | None = None,
        sync_interval_hours: int | None = None,
        webhook_enabled: bool | None = None,
    ) -> GitHubRepository:
        """Update repository configuration.
        
        Args:
            repository_id: Repository ID
            sync_enabled: Enable/disable sync
            auto_sync_enabled: Enable/disable auto sync
            sync_branches: Branches to sync
            sync_content_types: Content types to sync
            sync_interval_hours: Sync interval
            webhook_enabled: Enable/disable webhook
            
        Returns:
            Updated repository
            
        Raises:
            NotFound: If repository not found
        """
        repository = await self.get_repository(repository_id)
        
        if sync_enabled is not None:
            repository.sync_enabled = sync_enabled
        
        if auto_sync_enabled is not None:
            repository.auto_sync_enabled = auto_sync_enabled
        
        if sync_branches is not None:
            repository.sync_branches = sync_branches
        
        if sync_content_types is not None:
            repository.sync_content_types = sync_content_types
        
        if sync_interval_hours is not None:
            repository.sync_interval_hours = sync_interval_hours
        
        if webhook_enabled is not None:
            repository.webhook_enabled = webhook_enabled
        
        repository.updated_at = datetime.now(UTC)
        await self.session.flush()
        
        # Emit audit event
        await audit_emit(
            event_type="github.repository.updated",
            actor_id=str(repository.org_id),
            org_id=str(repository.org_id),
            resource_type="github_repository",
            resource_id=str(repository_id),
            details={
                "repository_full_name": repository.repository_full_name,
                "sync_enabled": repository.sync_enabled,
                "auto_sync_enabled": repository.auto_sync_enabled,
            },
        )
        
        logger.info(
            f"Updated repository {repository.repository_full_name}",
            extra={
                "org_id": str(repository.org_id),
                "repository_id": str(repository_id),
                "repository_full_name": repository.repository_full_name
            }
        )
        
        return repository
    
    async def delete_repository(self, repository_id: uuid.UUID) -> None:
        """Delete a repository.
        
        Args:
            repository_id: Repository ID
            
        Raises:
            NotFound: If repository not found
        """
        repository = await self.get_repository(repository_id)
        
        await self.session.delete(repository)
        await self.session.flush()
        
        # Emit audit event
        await audit_emit(
            event_type="github.repository.deleted",
            actor_id=str(repository.org_id),
            org_id=str(repository.org_id),
            resource_type="github_repository",
            resource_id=str(repository_id),
            details={
                "repository_full_name": repository.repository_full_name,
                "github_repository_id": repository.github_repository_id,
            },
        )
        
        logger.info(
            f"Deleted repository {repository.repository_full_name}",
            extra={
                "org_id": str(repository.org_id),
                "repository_id": str(repository_id),
                "repository_full_name": repository.repository_full_name,
                "github_repository_id": repository.github_repository_id
            }
        )
    
    async def _fetch_repositories(
        self,
        access_token: str,
        visibility: str = "all",
        sort: str = "updated",
        per_page: int = 100,
        page: int = 1,
    ) -> list[dict[str, Any]]:
        """Fetch repositories from GitHub API.
        
        Args:
            access_token: GitHub access token
            visibility: Repository visibility
            sort: Sort order
            per_page: Results per page
            page: Page number
            
        Returns:
            List of repository dictionaries
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{self.api_base_url}/user/repos",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                params={
                    "visibility": visibility,
                    "sort": sort,
                    "per_page": per_page,
                    "page": page,
                },
            )
            
            if response.status_code != 200:
                logger.error(
                    f"Failed to fetch repositories: {response.status_code}",
                    extra={"status_code": response.status_code}
                )
                raise ValidationError(
                    f"Failed to fetch repositories: {response.status_code}"
                )
            
            return response.json()
    
    async def _fetch_branches(
        self,
        access_token: str,
        repository_full_name: str,
    ) -> list[dict[str, Any]]:
        """Fetch branches from GitHub API.
        
        Args:
            access_token: GitHub access token
            repository_full_name: Repository full name
            
        Returns:
            List of branch dictionaries
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{self.api_base_url}/repos/{repository_full_name}/branches",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
            )
            
            if response.status_code != 200:
                logger.error(
                    f"Failed to fetch branches for {repository_full_name}: {response.status_code}",
                    extra={
                        "status_code": response.status_code,
                        "repository_full_name": repository_full_name
                    }
                )
                raise ValidationError(
                    f"Failed to fetch branches: {response.status_code}"
                )
            
            return response.json()
    
    async def _fetch_repository_metadata(
        self,
        access_token: str,
        repository_full_name: str,
    ) -> dict[str, Any]:
        """Fetch repository metadata from GitHub API.
        
        Args:
            access_token: GitHub access token
            repository_full_name: Repository full name
            
        Returns:
            Repository metadata dictionary
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{self.api_base_url}/repos/{repository_full_name}",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
            )
            
            if response.status_code != 200:
                logger.error(
                    f"Failed to fetch repository metadata for {repository_full_name}: {response.status_code}",
                    extra={
                        "status_code": response.status_code,
                        "repository_full_name": repository_full_name
                    }
                )
                raise ValidationError(
                    f"Failed to fetch repository metadata: {response.status_code}"
                )
            
            return response.json()
    
    async def _validate_repository_permissions(
        self,
        access_token: str,
        repository_full_name: str,
    ) -> bool:
        """Validate that we have permission to access repository.
        
        Args:
            access_token: GitHub access token
            repository_full_name: Repository full name
            
        Returns:
            True if we have permission
        """
        try:
            metadata = await self._fetch_repository_metadata(
                access_token=access_token,
                repository_full_name=repository_full_name,
            )
            
            # Check permissions in response
            permissions = metadata.get("permissions", {})
            return permissions.get("pull", False) or permissions.get("push", False)
            
        except Exception as e:
            logger.error(
                f"Failed to validate permissions for {repository_full_name}: {str(e)}",
                extra={
                    "repository_full_name": repository_full_name,
                    "error": str(e)
                }
            )
            return False