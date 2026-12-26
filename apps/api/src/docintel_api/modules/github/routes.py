"""GitHub API routes.

Per Sprint 8 requirements for GitHub MCP Connector.
Implements REST API endpoints for GitHub integration.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.dependencies.db import get_db
from docintel_api.dependencies.org import get_current_org
from docintel_api.kernel.errors import Conflict, NotFound, PermissionDenied, ValidationError
from docintel_api.modules.github.schemas import (
    GitHubBranchListResponse,
    GitHubBranchResponse,
    GitHubConnectionCreate,
    GitHubConnectionListResponse,
    GitHubConnectionResponse,
    GitHubConnectionUpdate,
    GitHubErrorResponse,
    GitHubMetricsResponse,
    GitHubOAuthCallbackRequest,
    GitHubOAuthUrlResponse,
    GitHubRepositoryCreate,
    GitHubRepositoryDiscoveryListResponse,
    GitHubRepositoryDiscoveryResponse,
    GitHubRepositoryListResponse,
    GitHubRepositoryResponse,
    GitHubRepositoryUpdate,
    GitHubSyncHistoryListResponse,
    GitHubSyncHistoryResponse,
    GitHubSyncRequest,
    GitHubSyncResponse,
    GitHubWebhookCreate,
    GitHubWebhookResponse,
    GitHubWebhookUpdate,
)
from docintel_api.modules.github.services.content_service import GitHubContentService
from docintel_api.modules.github.services.metrics_service import GitHubMetricsService
from docintel_api.modules.github.services.oauth_service import GitHubOAuthService
from docintel_api.modules.github.services.repository_service import GitHubRepositoryService
from docintel_api.modules.github.services.sync_service import GitHubSyncService
from docintel_api.modules.github.services.webhook_service import GitHubWebhookService

router = APIRouter(prefix="/github", tags=["github"])
security = HTTPBearer(auto_error=False)


# =============================================================================
# OAuth Endpoints
# =============================================================================


@router.post("/oauth/url", response_model=GitHubOAuthUrlResponse)
async def get_oauth_url(
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubOAuthUrlResponse:
    """Generate GitHub OAuth authorization URL."""
    try:
        oauth_service = GitHubOAuthService(db)
        org_id = uuid.UUID(current_org["id"])
        
        result = await oauth_service.generate_oauth_url(org_id)
        
        return GitHubOAuthUrlResponse(
            oauth_url=result["oauth_url"],
            state=result["state"],
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate OAuth URL: {str(e)}",
        )


@router.post("/oauth/callback", response_model=GitHubConnectionResponse)
async def oauth_callback(
    request: GitHubOAuthCallbackRequest,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubConnectionResponse:
    """Handle GitHub OAuth callback."""
    try:
        oauth_service = GitHubOAuthService(db)
        
        # Exchange code for token
        token_data = await oauth_service.exchange_code_for_token(
            code=request.code,
            state=request.state,
        )
        
        # Create connection
        connection = await oauth_service.create_connection(
            access_token=token_data["access_token"],
            refresh_token=token_data["refresh_token"],
            token_expires_at=token_data["token_expires_at"],
            scopes=token_data["scope"],
            user_info=token_data["user_info"],
            org_id=token_data["org_id"],
        )
        
        return GitHubConnectionResponse(
            id=connection.id,
            github_username=connection.github_username,
            github_email=connection.github_email,
            status=connection.status,
            scopes=connection.scopes,
            last_used_at=connection.last_used_at,
            last_sync_at=connection.last_sync_at,
            created_at=connection.created_at,
            last_error=connection.last_error,
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Conflict as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"OAuth callback failed: {str(e)}",
        )


# =============================================================================
# Connection Endpoints
# =============================================================================


@router.get("/connections", response_model=GitHubConnectionListResponse)
async def list_connections(
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubConnectionListResponse:
    """List all GitHub connections for the organization."""
    try:
        oauth_service = GitHubOAuthService(db)
        org_id = uuid.UUID(current_org["id"])
        
        connections = await oauth_service.list_connections(org_id)
        
        return GitHubConnectionListResponse(
            connections=[
                GitHubConnectionResponse(
                    id=conn.id,
                    github_username=conn.github_username,
                    github_email=conn.github_email,
                    status=conn.status,
                    scopes=conn.scopes,
                    last_used_at=conn.last_used_at,
                    last_sync_at=conn.last_sync_at,
                    created_at=conn.created_at,
                    last_error=conn.last_error,
                )
                for conn in connections
            ],
            total=len(connections),
            page=1,
            page_size=len(connections),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list connections: {str(e)}",
        )


@router.get("/connections/{connection_id}", response_model=GitHubConnectionResponse)
async def get_connection(
    connection_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubConnectionResponse:
    """Get a specific GitHub connection."""
    try:
        oauth_service = GitHubOAuthService(db)
        
        connection = await oauth_service.get_connection(connection_id)
        
        return GitHubConnectionResponse(
            id=connection.id,
            github_username=connection.github_username,
            github_email=connection.github_email,
            status=connection.status,
            scopes=connection.scopes,
            last_used_at=connection.last_used_at,
            last_sync_at=connection.last_sync_at,
            created_at=connection.created_at,
            last_error=connection.last_error,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get connection: {str(e)}",
        )


@router.delete("/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(
    connection_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a GitHub connection."""
    try:
        oauth_service = GitHubOAuthService(db)
        
        await oauth_service.delete_connection(connection_id)
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete connection: {str(e)}",
        )


# =============================================================================
# Repository Discovery Endpoints
# =============================================================================


@router.get(
    "/connections/{connection_id}/repositories/discover",
    response_model=GitHubRepositoryDiscoveryListResponse,
)
async def discover_repositories(
    connection_id: uuid.UUID,
    visibility: str = "all",
    sort: str = "updated",
    per_page: int = 100,
    page: int = 1,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubRepositoryDiscoveryListResponse:
    """Discover repositories accessible via the connection."""
    try:
        repo_service = GitHubRepositoryService(db)
        
        repositories = await repo_service.discover_repositories(
            connection_id=connection_id,
            visibility=visibility,
            sort=sort,
            per_page=per_page,
            page=page,
        )
        
        return GitHubRepositoryDiscoveryListResponse(
            repositories=[
                GitHubRepositoryDiscoveryResponse(
                    github_repository_id=repo["id"],
                    repository_name=repo["name"],
                    repository_full_name=repo["full_name"],
                    description=repo.get("description"),
                    language=repo.get("language"),
                    stargazers_count=repo["stargazers_count"],
                    forks_count=repo["forks_count"],
                    open_issues_count=repo["open_issues_count"],
                    is_private=repo["private"],
                    permissions=repo["permissions"],
                    default_branch=repo["default_branch"],
                    updated_at=datetime.fromisoformat(repo["updated_at"].replace("Z", "+00:00")),
                )
                for repo in repositories
            ],
            total=len(repositories),
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to discover repositories: {str(e)}",
        )


@router.get(
    "/connections/{connection_id}/repositories/{repository_full_name}/branches",
    response_model=GitHubBranchListResponse,
)
async def get_repository_branches(
    connection_id: uuid.UUID,
    repository_full_name: str,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubBranchListResponse:
    """Get branches for a repository."""
    try:
        repo_service = GitHubRepositoryService(db)
        
        branches = await repo_service.get_repository_branches(
            connection_id=connection_id,
            repository_full_name=repository_full_name,
        )
        
        return GitHubBranchListResponse(
            branches=[
                GitHubBranchResponse(
                    name=branch["name"],
                    commit_sha=branch["commit"]["sha"],
                    commit_message=branch["commit"].get("commit", {}).get("message"),
                    protected=branch["protected"],
                )
                for branch in branches
            ],
            total=len(branches),
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get branches: {str(e)}",
        )


# =============================================================================
# Repository Management Endpoints
# =============================================================================


@router.post("/repositories", response_model=GitHubRepositoryResponse, status_code=status.HTTP_201_CREATED)
async def add_repository(
    repository_data: GitHubRepositoryCreate,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubRepositoryResponse:
    """Add a repository for synchronization."""
    try:
        repo_service = GitHubRepositoryService(db)
        
        repository = await repo_service.add_repository(
            connection_id=repository_data.github_repository_id,  # This should be connection_id
            github_repository_id=repository_data.github_repository_id,
            repository_name=repository_data.repository_name,
            repository_full_name=repository_data.repository_full_name,
            repository_url=repository_data.repository_url,
            default_branch=repository_data.default_branch,
            sync_branches=repository_data.sync_branches,
            sync_content_types=repository_data.sync_content_types,
            sync_interval_hours=repository_data.sync_interval_hours,
            webhook_enabled=repository_data.webhook_enabled,
        )
        
        return GitHubRepositoryResponse(
            id=repository.id,
            connection_id=repository.connection_id,
            github_repository_id=repository.github_repository_id,
            repository_name=repository.repository_name,
            repository_full_name=repository.repository_full_name,
            repository_url=repository.repository_url,
            default_branch=repository.default_branch,
            sync_branches=repository.sync_branches,
            is_active=repository.is_active,
            sync_enabled=repository.sync_enabled,
            auto_sync_enabled=repository.auto_sync_enabled,
            sync_content_types=repository.sync_content_types,
            sync_status=repository.sync_status,
            last_sync_at=repository.last_sync_at,
            last_successful_sync_at=repository.last_successful_sync_at,
            next_sync_at=repository.next_sync_at,
            total_files=repository.total_files,
            synced_files=repository.synced_files,
            failed_files=repository.failed_files,
            description=repository.description,
            language=repository.language,
            stargazers_count=repository.stargazers_count,
            forks_count=repository.forks_count,
            open_issues_count=repository.open_issues_count,
            is_private=repository.is_private,
            webhook_enabled=repository.webhook_enabled,
            sync_interval_hours=repository.sync_interval_hours,
            created_at=repository.created_at,
            updated_at=repository.updated_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Conflict as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except PermissionDenied as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to add repository: {str(e)}",
        )


@router.get("/repositories", response_model=GitHubRepositoryListResponse)
async def list_repositories(
    connection_id: uuid.UUID | None = None,
    is_active: bool | None = None,
    sync_enabled: bool | None = None,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubRepositoryListResponse:
    """List repositories with optional filters."""
    try:
        repo_service = GitHubRepositoryService(db)
        org_id = uuid.UUID(current_org["id"])
        
        repositories = await repo_service.list_repositories(
            connection_id=connection_id,
            org_id=org_id,
            is_active=is_active,
            sync_enabled=sync_enabled,
        )
        
        return GitHubRepositoryListResponse(
            repositories=[
                GitHubRepositoryResponse(
                    id=repo.id,
                    connection_id=repo.connection_id,
                    github_repository_id=repo.github_repository_id,
                    repository_name=repo.repository_name,
                    repository_full_name=repo.repository_full_name,
                    repository_url=repo.repository_url,
                    default_branch=repo.default_branch,
                    sync_branches=repo.sync_branches,
                    is_active=repo.is_active,
                    sync_enabled=repo.sync_enabled,
                    auto_sync_enabled=repo.auto_sync_enabled,
                    sync_content_types=repo.sync_content_types,
                    sync_status=repo.sync_status,
                    last_sync_at=repo.last_sync_at,
                    last_successful_sync_at=repo.last_successful_sync_at,
                    next_sync_at=repo.next_sync_at,
                    total_files=repo.total_files,
                    synced_files=repo.synced_files,
                    failed_files=repo.failed_files,
                    description=repo.description,
                    language=repo.language,
                    stargazers_count=repo.stargazers_count,
                    forks_count=repo.forks_count,
                    open_issues_count=repo.open_issues_count,
                    is_private=repo.is_private,
                    webhook_enabled=repo.webhook_enabled,
                    sync_interval_hours=repo.sync_interval_hours,
                    created_at=repo.created_at,
                    updated_at=repo.updated_at,
                )
                for repo in repositories
            ],
            total=len(repositories),
            page=1,
            page_size=len(repositories),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list repositories: {str(e)}",
        )


@router.get("/repositories/{repository_id}", response_model=GitHubRepositoryResponse)
async def get_repository(
    repository_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubRepositoryResponse:
    """Get a specific repository."""
    try:
        repo_service = GitHubRepositoryService(db)
        
        repository = await repo_service.get_repository(repository_id)
        
        return GitHubRepositoryResponse(
            id=repository.id,
            connection_id=repository.connection_id,
            github_repository_id=repository.github_repository_id,
            repository_name=repository.repository_name,
            repository_full_name=repository.repository_full_name,
            repository_url=repository.repository_url,
            default_branch=repository.default_branch,
            sync_branches=repository.sync_branches,
            is_active=repository.is_active,
            sync_enabled=repository.sync_enabled,
            auto_sync_enabled=repository.auto_sync_enabled,
            sync_content_types=repository.sync_content_types,
            sync_status=repository.sync_status,
            last_sync_at=repository.last_sync_at,
            last_successful_sync_at=repository.last_successful_sync_at,
            next_sync_at=repository.next_sync_at,
            total_files=repository.total_files,
            synced_files=repository.synced_files,
            failed_files=repository.failed_files,
            description=repository.description,
            language=repository.language,
            stargazers_count=repository.stargazers_count,
            forks_count=repository.forks_count,
            open_issues_count=repository.open_issues_count,
            is_private=repository.is_private,
            webhook_enabled=repository.webhook_enabled,
            sync_interval_hours=repository.sync_interval_hours,
            created_at=repository.created_at,
            updated_at=repository.updated_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get repository: {str(e)}",
        )


@router.patch("/repositories/{repository_id}", response_model=GitHubRepositoryResponse)
async def update_repository(
    repository_id: uuid.UUID,
    update_data: GitHubRepositoryUpdate,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubRepositoryResponse:
    """Update repository configuration."""
    try:
        repo_service = GitHubRepositoryService(db)
        
        repository = await repo_service.update_repository(
            repository_id=repository_id,
            sync_enabled=update_data.sync_enabled,
            auto_sync_enabled=update_data.auto_sync_enabled,
            sync_branches=update_data.sync_branches,
            sync_content_types=update_data.sync_content_types,
            sync_interval_hours=update_data.sync_interval_hours,
            webhook_enabled=update_data.webhook_enabled,
        )
        
        return GitHubRepositoryResponse(
            id=repository.id,
            connection_id=repository.connection_id,
            github_repository_id=repository.github_repository_id,
            repository_name=repository.repository_name,
            repository_full_name=repository.repository_full_name,
            repository_url=repository.repository_url,
            default_branch=repository.default_branch,
            sync_branches=repository.sync_branches,
            is_active=repository.is_active,
            sync_enabled=repository.sync_enabled,
            auto_sync_enabled=repository.auto_sync_enabled,
            sync_content_types=repository.sync_content_types,
            sync_status=repository.sync_status,
            last_sync_at=repository.last_sync_at,
            last_successful_sync_at=repository.last_successful_sync_at,
            next_sync_at=repository.next_sync_at,
            total_files=repository.total_files,
            synced_files=repository.synced_files,
            failed_files=repository.failed_files,
            description=repository.description,
            language=repository.language,
            stargazers_count=repository.stargazers_count,
            forks_count=repository.forks_count,
            open_issues_count=repository.open_issues_count,
            is_private=repository.is_private,
            webhook_enabled=repository.webhook_enabled,
            sync_interval_hours=repository.sync_interval_hours,
            created_at=repository.created_at,
            updated_at=repository.updated_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update repository: {str(e)}",
        )


@router.delete("/repositories/{repository_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_repository(
    repository_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a repository."""
    try:
        repo_service = GitHubRepositoryService(db)
        
        await repo_service.delete_repository(repository_id)
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete repository: {str(e)}",
        )


# =============================================================================
# Synchronization Endpoints
# =============================================================================


@router.post("/repositories/{repository_id}/sync", response_model=GitHubSyncResponse)
async def trigger_sync(
    repository_id: uuid.UUID,
    sync_request: GitHubSyncRequest,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubSyncResponse:
    """Trigger repository synchronization."""
    try:
        sync_service = GitHubSyncService(db)
        user_id = uuid.UUID(current_org["user_id"]) if "user_id" in current_org else None
        
        sync_history = await sync_service.trigger_sync(
            repository_id=repository_id,
            sync_type=sync_request.sync_type,
            branch=sync_request.branch,
            force_full_sync=sync_request.force_full_sync,
            triggered_by="user",
            triggered_by_user_id=user_id,
        )
        
        # Calculate estimated completion (rough estimate)
        estimated_completion = None
        if sync_history.started_at:
            # Assume 30 minutes for initial sync, 5 minutes for incremental
            duration_minutes = 30 if sync_history.sync_type == "initial" else 5
            estimated_completion = sync_history.started_at + timedelta(minutes=duration_minutes)
        
        return GitHubSyncResponse(
            sync_id=sync_history.id,
            repository_id=sync_history.repository_id,
            sync_type=sync_history.sync_type,
            status=sync_history.status,
            started_at=sync_history.started_at,
            estimated_completion=estimated_completion,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to trigger sync: {str(e)}",
        )


@router.get("/repositories/{repository_id}/sync/history", response_model=GitHubSyncHistoryListResponse)
async def get_sync_history(
    repository_id: uuid.UUID,
    limit: int = 50,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubSyncHistoryListResponse:
    """Get sync history for a repository."""
    try:
        sync_service = GitHubSyncService(db)
        
        sync_history = await sync_service.get_sync_history(
            repository_id=repository_id,
            limit=limit,
        )
        
        return GitHubSyncHistoryListResponse(
            sync_history=[
                GitHubSyncHistoryResponse(
                    id=sync.id,
                    repository_id=sync.repository_id,
                    sync_type=sync.sync_type,
                    status=sync.status,
                    started_at=sync.started_at,
                    completed_at=sync.completed_at,
                    duration_seconds=sync.duration_seconds,
                    files_processed=sync.files_processed,
                    files_succeeded=sync.files_succeeded,
                    files_failed=sync.files_failed,
                    files_skipped=sync.files_skipped,
                    content_stats=sync.content_stats,
                    branch=sync.branch,
                    commit_sha=sync.commit_sha,
                    commit_message=sync.commit_message,
                    triggered_by=sync.triggered_by,
                    error_message=sync.error_message,
                    retry_count=sync.retry_count,
                    created_at=sync.created_at,
                )
                for sync in sync_history
            ],
            total=len(sync_history),
            page=1,
            page_size=len(sync_history),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get sync history: {str(e)}",
        )


@router.get("/sync/{sync_id}", response_model=GitHubSyncHistoryResponse)
async def get_sync_status(
    sync_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubSyncHistoryResponse:
    """Get sync status."""
    try:
        sync_service = GitHubSyncService(db)
        
        sync_history = await sync_service.get_sync_status(sync_id)
        
        return GitHubSyncHistoryResponse(
            id=sync_history.id,
            repository_id=sync_history.repository_id,
            sync_type=sync_history.sync_type,
            status=sync_history.status,
            started_at=sync_history.started_at,
            completed_at=sync_history.completed_at,
            duration_seconds=sync_history.duration_seconds,
            files_processed=sync_history.files_processed,
            files_succeeded=sync_history.files_succeeded,
            files_failed=sync_history.files_failed,
            files_skipped=sync_history.files_skipped,
            content_stats=sync_history.content_stats,
            branch=sync_history.branch,
            commit_sha=sync_history.commit_sha,
            commit_message=sync_history.commit_message,
            triggered_by=sync_history.triggered_by,
            error_message=sync_history.error_message,
            retry_count=sync_history.retry_count,
            created_at=sync_history.created_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get sync status: {str(e)}",
        )


@router.post("/sync/{sync_id}/cancel", response_model=GitHubSyncHistoryResponse)
async def cancel_sync(
    sync_id: uuid.UUID,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubSyncHistoryResponse:
    """Cancel a running sync."""
    try:
        sync_service = GitHubSyncService(db)
        
        sync_history = await sync_service.cancel_sync(sync_id)
        
        return GitHubSyncHistoryResponse(
            id=sync_history.id,
            repository_id=sync_history.repository_id,
            sync_type=sync_history.sync_type,
            status=sync_history.status,
            started_at=sync_history.started_at,
            completed_at=sync_history.completed_at,
            duration_seconds=sync_history.duration_seconds,
            files_processed=sync_history.files_processed,
            files_succeeded=sync_history.files_succeeded,
            files_failed=sync_history.files_failed,
            files_skipped=sync_history.files_skipped,
            content_stats=sync_history.content_stats,
            branch=sync_history.branch,
            commit_sha=sync_history.commit_sha,
            commit_message=sync_history.commit_message,
            triggered_by=sync_history.triggered_by,
            error_message=sync_history.error_message,
            retry_count=sync_history.retry_count,
            created_at=sync_history.created_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to cancel sync: {str(e)}",
        )


# =============================================================================
# Webhook Endpoints
# =============================================================================


@router.post("/repositories/{repository_id}/webhooks", response_model=GitHubWebhookResponse, status_code=status.HTTP_201_CREATED)
async def create_webhook(
    repository_id: uuid.UUID,
    webhook_data: GitHubWebhookCreate,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> GitHubWebhookResponse:
    """Create a webhook configuration."""
    try:
        webhook_service = GitHubWebhookService(db)
        
        webhook = await webhook_service.create_webhook(
            repository_id=repository_id,
            events=webhook_data.events,
        )
        
        return GitHubWebhookResponse(
            id=webhook.id,
            connection_id=webhook.connection_id,
            repository_id=webhook.repository_id,
            webhook_id=webhook.webhook_id,
            webhook_url=webhook.webhook_url,
            events=webhook.events,
            is_active=webhook.is_active,
            last_delivery_at=webhook.last_delivery_at,
            total_deliveries=webhook.total_deliveries,
            successful_deliveries=webhook.successful_deliveries,
            failed_deliveries=webhook.failed_deliveries,
            created_at=webhook.created_at,
        )
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create webhook: {str(e)}",
        )


@router.post("/webhooks/{repository_id}", status_code=status.HTTP_202_ACCEPTED)
async def handle_webhook(
    repository_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Handle incoming GitHub webhook."""
    try:
        webhook_service = GitHubWebhookService(db)
        
        result = await webhook_service.handle_webhook(
            repository_id=repository_id,
            request=request,
        )
        
        return result
    except NotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        # Always return 202 to avoid GitHub retry storms
        logger.error(f"Webhook processing error: {str(e)}")
        return {"status": "error", "message": str(e)}


# =============================================================================
# Metrics Endpoints
# =============================================================================


@router.get("/metrics", response_model=list[GitHubMetricsResponse])
async def get_metrics(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    current_org: dict[str, Any] = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> list[GitHubMetricsResponse]:
    """Get GitHub metrics for the organization."""
    try:
        metrics_service = GitHubMetricsService(db)
        org_id = uuid.UUID(current_org["id"])
        
        metrics = await metrics_service.get_metrics(
            org_id=org_id,
            start_date=start_date,
            end_date=end_date,
        )
        
        return [
            GitHubMetricsResponse(
                metric_date=m.metric_date,
                active_connections=m.active_connections,
                total_connections=m.total_connections,
                active_repositories=m.active_repositories,
                total_repositories=m.total_repositories,
                syncs_completed=m.syncs_completed,
                syncs_failed=m.syncs_failed,
                syncs_cancelled=m.syncs_cancelled,
                files_indexed=m.files_indexed,
                files_failed=m.files_failed,
                avg_sync_duration_seconds=m.avg_sync_duration_seconds,
                avg_webhook_latency_ms=m.avg_webhook_latency_ms,
                api_calls_made=m.api_calls_made,
                api_rate_limit_hits=m.api_rate_limit_hits,
                webhooks_received=m.webhooks_received,
                webhooks_processed=m.webhooks_processed,
                webhooks_failed=m.webhooks_failed,
                content_type_stats=m.content_type_stats,
            )
            for m in metrics
        ]
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get metrics: {str(e)}",
        )