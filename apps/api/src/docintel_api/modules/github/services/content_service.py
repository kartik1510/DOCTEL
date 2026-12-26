"""GitHub content ingestion service.

Per Sprint 8 requirements for GitHub MCP Connector.
Implements content ingestion through the existing document pipeline.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.errors import NotFound, ValidationError
from docintel_api.kernel.log import get_logger

logger = get_logger(__name__)

GITHUB_API_BASE_URL = os.getenv("GITHUB_API_BASE_URL", "https://api.github.com")


class GitHubContentService:
    """Service for GitHub content ingestion."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize GitHub content service.
        
        Args:
            session: Database session
        """
        self.session = session
        self.api_base_url = GITHUB_API_BASE_URL
    
    async def fetch_file_content(
        self,
        access_token: str,
        repository_full_name: str,
        file_path: str,
        ref: str | None = None,
    ) -> dict[str, Any]:
        """Fetch file content from GitHub.
        
        Args:
            access_token: GitHub access token
            repository_full_name: Repository full name
            file_path: Path to file
            ref: Git reference (branch, tag, or commit SHA)
            
        Returns:
            Dictionary with file content and metadata
            
        Raises:
            ValidationError: If file fetch fails
        """
        params = {}
        if ref:
            params["ref"] = ref
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{self.api_base_url}/repos/{repository_full_name}/contents/{file_path}",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                params=params,
            )
            
            if response.status_code != 200:
                logger.error(
                    f"Failed to fetch file {file_path}: {response.status_code}",
                    extra={
                        "status_code": response.status_code,
                        "repository_full_name": repository_full_name,
                        "file_path": file_path
                    }
                )
                raise ValidationError(
                    f"Failed to fetch file {file_path}: {response.status_code}"
                )
            
            data = response.json()
            
            # Check if file is too large
            if data.get("size", 0) > 1024 * 1024:  # 1MB
                logger.warning(
                    f"File {file_path} is too large ({data['size']} bytes)",
                    extra={
                        "file_path": file_path,
                        "size": data['size']
                    }
                )
                raise ValidationError(f"File {file_path} is too large")
            
            # Decode base64 content if it's a file
            if data.get("type") == "file" and "content" in data:
                import base64
                content = base64.b64decode(data["content"]).decode("utf-8")
                data["decoded_content"] = content
            
            return data
    
    async def fetch_repository_tree(
        self,
        access_token: str,
        repository_full_name: str,
        ref: str | None = None,
        recursive: bool = True,
    ) -> list[dict[str, Any]]:
        """Fetch repository file tree.
        
        Args:
            access_token: GitHub access token
            repository_full_name: Repository full name
            ref: Git reference (branch, tag, or commit SHA)
            recursive: Fetch recursively
            
        Returns:
            List of tree items
            
        Raises:
            ValidationError: If tree fetch fails
        """
        params = {}
        if ref:
            params["ref"] = ref
        if recursive:
            params["recursive"] = "1"
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{self.api_base_url}/repos/{repository_full_name}/git/trees/{ref or 'HEAD'}",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                params=params,
            )
            
            if response.status_code != 200:
                logger.error(
                    f"Failed to fetch repository tree: {response.status_code}",
                    extra={
                        "status_code": response.status_code,
                        "repository_full_name": repository_full_name
                    }
                )
                raise ValidationError(
                    f"Failed to fetch repository tree: {response.status_code}"
                )
            
            data = response.json()
            return data.get("tree", [])
    
    async def fetch_issues(
        self,
        access_token: str,
        repository_full_name: str,
        state: str = "all",
        per_page: int = 100,
        page: int = 1,
    ) -> list[dict[str, Any]]:
        """Fetch issues from GitHub.
        
        Args:
            access_token: GitHub access token
            repository_full_name: Repository full name
            state: Issue state (open, closed, all)
            per_page: Results per page
            page: Page number
            
        Returns:
            List of issues
            
        Raises:
            ValidationError: If issues fetch fails
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{self.api_base_url}/repos/{repository_full_name}/issues",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                params={
                    "state": state,
                    "per_page": per_page,
                    "page": page,
                },
            )
            
            if response.status_code != 200:
                logger.error(
                    f"Failed to fetch issues: {response.status_code}",
                    extra={
                        "status_code": response.status_code,
                        "repository_full_name": repository_full_name
                    }
                )
                raise ValidationError(
                    f"Failed to fetch issues: {response.status_code}"
                )
            
            return response.json()
    
    async def fetch_pull_requests(
        self,
        access_token: str,
        repository_full_name: str,
        state: str = "all",
        per_page: int = 100,
        page: int = 1,
    ) -> list[dict[str, Any]]:
        """Fetch pull requests from GitHub.
        
        Args:
            access_token: GitHub access token
            repository_full_name: Repository full name
            state: PR state (open, closed, all)
            per_page: Results per page
            page: Page number
            
        Returns:
            List of pull requests
            
        Raises:
            ValidationError: If PRs fetch fails
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{self.api_base_url}/repos/{repository_full_name}/pulls",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                params={
                    "state": state,
                    "per_page": per_page,
                    "page": page,
                },
            )
            
            if response.status_code != 200:
                logger.error(
                    f"Failed to fetch pull requests: {response.status_code}",
                    extra={
                        "status_code": response.status_code,
                        "repository_full_name": repository_full_name
                    }
                )
                raise ValidationError(
                    f"Failed to fetch pull requests: {response.status_code}"
                )
            
            return response.json()
    
    async def fetch_releases(
        self,
        access_token: str,
        repository_full_name: str,
        per_page: int = 100,
        page: int = 1,
    ) -> list[dict[str, Any]]:
        """Fetch releases from GitHub.
        
        Args:
            access_token: GitHub access token
            repository_full_name: Repository full name
            per_page: Results per page
            page: Page number
            
        Returns:
            List of releases
            
        Raises:
            ValidationError: If releases fetch fails
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{self.api_base_url}/repos/{repository_full_name}/releases",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                params={
                    "per_page": per_page,
                    "page": page,
                },
            )
            
            if response.status_code != 200:
                logger.error(
                    f"Failed to fetch releases: {response.status_code}",
                    extra={
                        "status_code": response.status_code,
                        "repository_full_name": repository_full_name
                    }
                )
                raise ValidationError(
                    f"Failed to fetch releases: {response.status_code}"
                )
            
            return response.json()
    
    async def fetch_commits(
        self,
        access_token: str,
        repository_full_name: str,
        sha: str | None = None,
        per_page: int = 100,
        page: int = 1,
    ) -> list[dict[str, Any]]:
        """Fetch commits from GitHub.
        
        Args:
            access_token: GitHub access token
            repository_full_name: Repository full name
            sha: SHA or branch to start listing commits from
            per_page: Results per page
            page: Page number
            
        Returns:
            List of commits
            
        Raises:
            ValidationError: If commits fetch fails
        """
        params = {
            "per_page": per_page,
            "page": page,
        }
        if sha:
            params["sha"] = sha
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                f"{self.api_base_url}/repos/{repository_full_name}/commits",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                params=params,
            )
            
            if response.status_code != 200:
                logger.error(
                    f"Failed to fetch commits: {response.status_code}",
                    extra={
                        "status_code": response.status_code,
                        "repository_full_name": repository_full_name
                    }
                )
                raise ValidationError(
                    f"Failed to fetch commits: {response.status_code}"
                )
            
            return response.json()
    
    async def ingest_file_to_document_pipeline(
        self,
        org_id: uuid.UUID,
        repository_id: uuid.UUID,
        file_path: str,
        content: str,
        content_type: str,
        metadata: dict[str, Any],
    ) -> uuid.UUID | None:
        """Ingest file content into the document pipeline.
        
        This is a placeholder that should be implemented to integrate with
        the existing document service. In production, this would:
        1. Create a document record
        2. Store the content
        3. Trigger parsing and chunking
        4. Generate embeddings
        5. Index in the hybrid search
        
        Args:
            org_id: Organization ID
            repository_id: Repository ID
            file_path: File path
            content: File content
            content_type: Type of content
            metadata: Additional metadata
            
        Returns:
            Document ID if successful, None otherwise
        """
        # Placeholder implementation
        # In production, this would call the document service
        
        logger.info(
            f"Ingesting file {file_path} into document pipeline",
            extra={
                "org_id": str(org_id),
                "repository_id": str(repository_id),
                "file_path": file_path,
                "content_type": content_type,
                "content_length": len(content)
            }
        )
        
        # Deferred to v1.0.1 — wire to documents.service.DocumentService.create
        # (file content is read above; document record creation is the missing link).
        
        return None
    
    async def ingest_issue_to_document_pipeline(
        self,
        org_id: uuid.UUID,
        repository_id: uuid.UUID,
        issue: dict[str, Any],
    ) -> uuid.UUID | None:
        """Ingest GitHub issue into the document pipeline.
        
        Args:
            org_id: Organization ID
            repository_id: Repository ID
            issue: Issue data from GitHub
            
        Returns:
            Document ID if successful, None otherwise
        """
        # Create content from issue
        content = f"""
# Issue #{issue['number']}: {issue['title']}

**State:** {issue['state']}
**Author:** {issue['user']['login']}
**Created:** {issue['created_at']}
**Updated:** {issue['updated_at']}

## Description
{issue.get('body', 'No description provided.')}

## Comments
This issue has {issue.get('comments', 0)} comments.
"""
        
        metadata = {
            "source": "github",
            "source_type": "issue",
            "repository_id": str(repository_id),
            "issue_number": issue['number'],
            "issue_state": issue['state'],
            "issue_author": issue['user']['login'],
            "issue_url": issue['html_url'],
            "github_created_at": issue['created_at'],
            "github_updated_at": issue['updated_at'],
        }
        
        return await self.ingest_file_to_document_pipeline(
            org_id=org_id,
            repository_id=repository_id,
            file_path=f"issues/{issue['number']}.md",
            content=content,
            content_type="issue",
            metadata=metadata,
        )
    
    async def ingest_pull_request_to_document_pipeline(
        self,
        org_id: uuid.UUID,
        repository_id: uuid.UUID,
        pull_request: dict[str, Any],
    ) -> uuid.UUID | None:
        """Ingest GitHub pull request into the document pipeline.
        
        Args:
            org_id: Organization ID
            repository_id: Repository ID
            pull_request: PR data from GitHub
            
        Returns:
            Document ID if successful, None otherwise
        """
        # Create content from PR
        content = f"""
# Pull Request #{pull_request['number']}: {pull_request['title']}

**State:** {pull_request['state']}
**Author:** {pull_request['user']['login']}
**Branch:** {pull_request['head']['ref']} → {pull_request['base']['ref']}
**Created:** {pull_request['created_at']}
**Updated:** {pull_request['updated_at']}

## Description
{pull_request.get('body', 'No description provided.')}

## Changes
**Additions:** +{pull_request.get('additions', 0)}
**Deletions:** -{pull_request.get('deletions', 0)}
**Files changed:** {pull_request.get('changed_files', 0)}

## Reviews
This PR has {pull_request.get('review_comments', 0)} review comments.
"""
        
        metadata = {
            "source": "github",
            "source_type": "pull_request",
            "repository_id": str(repository_id),
            "pr_number": pull_request['number'],
            "pr_state": pull_request['state'],
            "pr_author": pull_request['user']['login'],
            "pr_head_branch": pull_request['head']['ref'],
            "pr_base_branch": pull_request['base']['ref'],
            "pr_url": pull_request['html_url'],
            "github_created_at": pull_request['created_at'],
            "github_updated_at": pull_request['updated_at'],
        }
        
        return await self.ingest_file_to_document_pipeline(
            org_id=org_id,
            repository_id=repository_id,
            file_path=f"pull_requests/{pull_request['number']}.md",
            content=content,
            content_type="pull_request",
            metadata=metadata,
        )
    
    async def ingest_release_to_document_pipeline(
        self,
        org_id: uuid.UUID,
        repository_id: uuid.UUID,
        release: dict[str, Any],
    ) -> uuid.UUID | None:
        """Ingest GitHub release into the document pipeline.
        
        Args:
            org_id: Organization ID
            repository_id: Repository ID
            release: Release data from GitHub
            
        Returns:
            Document ID if successful, None otherwise
        """
        # Create content from release
        content = f"""
# Release {release['tag_name']}

**Name:** {release.get('name', release['tag_name'])}
**Author:** {release['author']['login']}
**Published:** {release.get('published_at', 'Not published')}
**Draft:** {release.get('draft', False)}
**Prerelease:** {release.get('prerelease', False)}

## Release Notes
{release.get('body', 'No release notes provided.')}

## Assets
This release includes {len(release.get('assets', []))} assets.
"""
        
        metadata = {
            "source": "github",
            "source_type": "release",
            "repository_id": str(repository_id),
            "release_tag_name": release['tag_name'],
            "release_name": release.get('name'),
            "release_author": release['author']['login'],
            "release_url": release['html_url'],
            "is_draft": release.get('draft', False),
            "is_prerelease": release.get('prerelease', False),
            "github_published_at": release.get('published_at'),
        }
        
        return await self.ingest_file_to_document_pipeline(
            org_id=org_id,
            repository_id=repository_id,
            file_path=f"releases/{release['tag_name']}.md",
            content=content,
            content_type="release",
            metadata=metadata,
        )
    
    def should_skip_file(self, file_path: str, file_size: int) -> tuple[bool, str]:
        """Determine if a file should be skipped during sync.
        
        Args:
            file_path: File path
            file_size: File size in bytes
            
        Returns:
            Tuple of (should_skip, reason)
        """
        # Check file size
        if file_size > 1024 * 1024:  # 1MB
            return True, f"File too large ({file_size} bytes)"
        
        # Check skip patterns
        skip_patterns = [
            "node_modules/", ".git/", "vendor/", "dist/", "build/", "__pycache__/",
            "target/", ".next/", ".nuxt/", "coverage/", ".vscode/", ".idea/",
            "*.min.js", "*.min.css", "*.pyc", "*.pyo", ".DS_Store", "Thumbs.db",
            "*.log", "*.tmp", "*.temp", ".env.local", ".env.*.local",
            "*.test.js.snap", "*.test.ts.snap", "*.snap",
            "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
            "Cargo.lock", "Gemfile.lock", "composer.lock",
        ]
        
        for pattern in skip_patterns:
            if pattern in file_path or file_path.endswith(pattern.replace("*", "")):
                return True, f"Matches skip pattern: {pattern}"
        
        # Check for binary files (by extension)
        binary_extensions = [
            ".exe", ".dll", ".so", ".dylib", ".bin", ".dat", ".db", ".sqlite",
            ".zip", ".tar", ".gz", ".rar", ".7z", ".iso", ".img", ".dmg",
            ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".svg", ".webp",
            ".mp3", ".mp4", ".avi", ".mov", ".wav", ".flac", ".ogg",
            ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
            ".ttf", ".otf", ".woff", ".woff2", ".eot",
        ]
        
        for ext in binary_extensions:
            if file_path.endswith(ext):
                return True, f"Binary file extension: {ext}"
        
        return False, ""
    
    def get_content_type(self, file_path: str) -> str:
        """Determine content type based on file path.
        
        Args:
            file_path: File path
            
        Returns:
            Content type string
        """
        # README files
        if file_path.lower().endswith("readme.md") or file_path.lower() == "readme":
            return "readme"
        
        # Markdown files
        if file_path.lower().endswith((".md", ".markdown")):
            return "markdown"
        
        # Source code files (determined by extension)
        source_extensions = [
            ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rs", ".c", ".cpp",
            ".h", ".hpp", ".cs", ".php", ".rb", ".swift", ".kt", ".scala", ".dart",
            ".lua", ".r", ".m", ".sh", ".bash", ".zsh", ".fish", ".ps1", ".sql",
            ".graphql", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".json",
            ".xml", ".html", ".css", ".scss", ".less", ".sass", ".vue", ".svelte",
        ]
        
        for ext in source_extensions:
            if file_path.endswith(ext):
                return "source_code"
        
        return "unknown"