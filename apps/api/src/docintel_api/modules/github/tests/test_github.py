"""GitHub module tests."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.asyncio
class TestGitHubOAuthService:
    """Tests for GitHub OAuth service."""
    
    async def test_generate_oauth_url(self, db_session: AsyncSession):
        """Test OAuth URL generation."""
        from docintel_api.modules.github.services.oauth_service import GitHubOAuthService
        import uuid
        
        oauth_service = GitHubOAuthService(db_session)
        org_id = uuid.uuid4()
        
        result = await oauth_service.generate_oauth_url(org_id)
        
        assert "oauth_url" in result
        assert "state" in result
        assert "github.com" in result["oauth_url"]
        assert "authorize" in result["oauth_url"]
    
    async def test_exchange_code_for_token(self, db_session: AsyncSession, mocker):
        """Test OAuth code exchange."""
        from docintel_api.modules.github.services.oauth_service import GitHubOAuthService
        import uuid
        
        # Mock HTTP responses
        mock_token_response = {
            "access_token": "test_token",
            "scope": "repo,read:org,read:user,user:email",
        }
        
        mock_user_response = {
            "id": 12345,
            "login": "testuser",
            "email": "test@example.com",
        }
        
        oauth_service = GitHubOAuthService(db_session)
        org_id = uuid.uuid4()
        
        # Mock the HTTP client
        mocker.patch("httpx.AsyncClient.post", return_value=mocker.MagicMock(
            status_code=200,
            json=lambda: mock_token_response
        ))
        mocker.patch("httpx.AsyncClient.get", return_value=mocker.MagicMock(
            status_code=200,
            json=lambda: mock_user_response
        ))
        
        result = await oauth_service.exchange_code_for_token(
            code="test_code",
            state=f"{org_id}:test_state",
        )
        
        assert result["access_token"] == "test_token"
        assert result["user_info"]["login"] == "testuser"
        assert result["org_id"] == org_id


@pytest.mark.asyncio
class TestGitHubRepositoryService:
    """Tests for GitHub repository service."""
    
    async def test_list_repositories(self, db_session: AsyncSession):
        """Test repository listing."""
        from docintel_api.modules.github.services.repository_service import GitHubRepositoryService
        import uuid
        
        repo_service = GitHubRepositoryService(db_session)
        org_id = uuid.uuid4()
        
        repositories = await repo_service.list_repositories(org_id=org_id)
        
        assert isinstance(repositories, list)
    
    async def test_discover_repositories(self, db_session: AsyncSession, mocker):
        """Test repository discovery."""
        from docintel_api.modules.github.services.repository_service import GitHubRepositoryService
        from docintel_api.modules.github.models import GitHubConnection, GitHubConnectionStatus
        import uuid
        
        # Create a test connection
        connection = GitHubConnection(
            org_id=uuid.uuid4(),
            github_user_id=12345,
            github_username="testuser",
            access_token="test_token",
            scopes=["repo"],
            status=GitHubConnectionStatus.ACTIVE,
        )
        db_session.add(connection)
        await db_session.flush()
        
        # Mock GitHub API response
        mock_repos = [
            {
                "id": 1,
                "name": "test-repo",
                "full_name": "testuser/test-repo",
                "private": False,
                "description": "Test repository",
                "language": "Python",
                "stargazers_count": 10,
                "forks_count": 5,
                "open_issues_count": 2,
                "permissions": {"pull": True, "push": True},
                "default_branch": "main",
                "updated_at": "2024-01-01T00:00:00Z",
            }
        ]
        
        mocker.patch("httpx.AsyncClient.get", return_value=mocker.MagicMock(
            status_code=200,
            json=lambda: mock_repos
        ))
        
        repo_service = GitHubRepositoryService(db_session)
        repositories = await repo_service.discover_repositories(
            connection_id=connection.id,
        )
        
        assert len(repositories) == 1
        assert repositories[0]["name"] == "test-repo"


@pytest.mark.asyncio
class TestGitHubSyncService:
    """Tests for GitHub sync service."""
    
    async def test_trigger_sync(self, db_session: AsyncSession, mocker):
        """Test sync triggering."""
        from docintel_api.modules.github.services.sync_service import GitHubSyncService
        from docintel_api.modules.github.models import (
            GitHubRepository,
            GitHubConnection,
            GitHubConnectionStatus,
        )
        import uuid
        
        # Create test data
        org_id = uuid.uuid4()
        connection = GitHubConnection(
            org_id=org_id,
            github_user_id=12345,
            github_username="testuser",
            access_token="test_token",
            scopes=["repo"],
            status=GitHubConnectionStatus.ACTIVE,
        )
        db_session.add(connection)
        await db_session.flush()
        
        repository = GitHubRepository(
            org_id=org_id,
            connection_id=connection.id,
            github_repository_id=1,
            repository_name="test-repo",
            repository_full_name="testuser/test-repo",
            repository_url="https://github.com/testuser/test-repo",
            default_branch="main",
            sync_branches=["main"],
            sync_content_types=["source_code"],
        )
        db_session.add(repository)
        await db_session.flush()
        
        # Mock the sync execution
        mocker.patch.object(
            GitHubSyncService,
            "_execute_sync",
            return_value=None,
        )
        
        sync_service = GitHubSyncService(db_session)
        sync_history = await sync_service.trigger_sync(
            repository_id=repository.id,
            sync_type="manual",
        )
        
        assert sync_history.sync_type == "manual"
        assert sync_history.repository_id == repository.id


@pytest.mark.asyncio
class TestGitHubWebhookService:
    """Tests for GitHub webhook service."""
    
    async def test_create_webhook(self, db_session: AsyncSession):
        """Test webhook creation."""
        from docintel_api.modules.github.services.webhook_service import GitHubWebhookService
        from docintel_api.modules.github.models import (
            GitHubRepository,
            GitHubConnection,
            GitHubConnectionStatus,
        )
        import uuid
        
        # Create test data
        org_id = uuid.uuid4()
        connection = GitHubConnection(
            org_id=org_id,
            github_user_id=12345,
            github_username="testuser",
            access_token="test_token",
            scopes=["repo"],
            status=GitHubConnectionStatus.ACTIVE,
        )
        db_session.add(connection)
        await db_session.flush()
        
        repository = GitHubRepository(
            org_id=org_id,
            connection_id=connection.id,
            github_repository_id=1,
            repository_name="test-repo",
            repository_full_name="testuser/test-repo",
            repository_url="https://github.com/testuser/test-repo",
            default_branch="main",
            sync_branches=["main"],
            sync_content_types=["source_code"],
        )
        db_session.add(repository)
        await db_session.flush()
        
        webhook_service = GitHubWebhookService(db_session)
        webhook = await webhook_service.create_webhook(
            repository_id=repository.id,
            events=["push", "pull_request"],
        )
        
        assert webhook.repository_id == repository.id
        assert webhook.is_active is True
        assert "push" in webhook.events
    
    async def test_verify_signature(self):
        """Test webhook signature verification."""
        from docintel_api.modules.github.services.webhook_service import GitHubWebhookService
        import hmac
        import hashlib
        
        webhook_service = GitHubWebhookService(None)  # No session needed for this method
        
        # Test data
        secret = "test_secret"
        payload = b"test_payload"
        
        # Generate valid signature
        signature = hmac.new(
            secret.encode("utf-8"),
            payload,
            hashlib.sha256,
        ).hexdigest()
        
        signature_header = f"sha256={signature}"
        
        # Test valid signature
        is_valid = webhook_service._verify_signature(
            payload,
            signature_header,
            secret,
        )
        assert is_valid is True
        
        # Test invalid signature
        invalid_signature = "invalid_signature"
        is_valid = webhook_service._verify_signature(
            payload,
            f"sha256={invalid_signature}",
            secret,
        )
        assert is_valid is False


@pytest.mark.asyncio
class TestGitHubContentService:
    """Tests for GitHub content service."""
    
    async def test_should_skip_file(self):
        """Test file skip logic."""
        from docintel_api.modules.github.services.content_service import GitHubContentService
        
        content_service = GitHubContentService(None)  # No session needed for this method
        
        # Test file that should be skipped
        should_skip, reason = content_service.should_skip_file("node_modules/package.json", 1000)
        assert should_skip is True
        assert "node_modules/" in reason
        
        # Test file that should not be skipped
        should_skip, reason = content_service.should_skip_file("src/main.py", 1000)
        assert should_skip is False
        
        # Test large file
        should_skip, reason = content_service.should_skip_file("large_file.txt", 2 * 1024 * 1024)
        assert should_skip is True
        assert "too large" in reason
    
    async def test_get_content_type(self):
        """Test content type detection."""
        from docintel_api.modules.github.services.content_service import GitHubContentService
        
        content_service = GitHubContentService(None)  # No session needed for this method
        
        # Test README
        content_type = content_service.get_content_type("README.md")
        assert content_type == "readme"
        
        # Test markdown
        content_type = content_service.get_content_type("docs/api.md")
        assert content_type == "markdown"
        
        # Test source code
        content_type = content_service.get_content_type("src/main.py")
        assert content_type == "source_code"
        
        # Test unknown
        content_type = content_service.get_content_type("data/file.bin")
        assert content_type == "unknown"


@pytest.mark.asyncio
class TestGitHubMetricsService:
    """Tests for GitHub metrics service."""
    
    async def test_collect_metrics(self, db_session: AsyncSession):
        """Test metrics collection."""
        from docintel_api.modules.github.services.metrics_service import GitHubMetricsService
        import uuid
        
        metrics_service = GitHubMetricsService(db_session)
        org_id = uuid.uuid4()
        
        metrics = await metrics_service.collect_metrics(org_id)
        
        assert metrics.org_id == org_id
        assert metrics.active_connections == 0
        assert metrics.total_connections == 0
    
    async def test_get_aggregate_metrics(self, db_session: AsyncSession):
        """Test aggregate metrics."""
        from docintel_api.modules.github.services.metrics_service import GitHubMetricsService
        import uuid
        
        metrics_service = GitHubMetricsService(db_session)
        org_id = uuid.uuid4()
        
        # Create some metrics
        await metrics_service.collect_metrics(org_id)
        
        aggregate = await metrics_service.get_aggregate_metrics(org_id)
        
        assert "total_connections" in aggregate
        assert "active_connections" in aggregate
        assert "sync_success_rate" in aggregate
        assert "webhook_success_rate" in aggregate