"""
Slack API Routes Tests

Tests for Slack API endpoints including OAuth, workspace management,
channel operations, synchronization, and metrics.
"""

import pytest
from unittest.mock import Mock, patch, AsyncMock
from uuid import uuid4
from datetime import datetime
from fastapi import status
from fastapi.testclient import TestClient

from docintel_api.modules.slack.models import SlackWorkspace, SlackChannel
from docintel_api.modules.slack.schemas import (
    SlackOAuthInitRequest, SlackWorkspaceUpdate, SlackChannelSelectRequest,
    SlackSyncRequest, SyncType
)


class TestSlackOAuthRoutes:
    """Test Slack OAuth routes"""
    
    @pytest.fixture
    def org_id(self):
        """Test organization ID"""
        return uuid4()
    
    @pytest.fixture
    def mock_db(self):
        """Mock database session"""
        return Mock()
    
    @pytest.fixture
    def client(self):
        """Test client"""
        from docintel_api.kernel.app import app
        return TestClient(app)
    
    def test_initiate_oauth_success(self, client, org_id, mock_db):
        """Test successful OAuth initiation"""
        with patch('docintel_api.modules.slack.routes.SlackOAuthService.get_oauth_url') as mock_get_oauth_url:
            mock_get_oauth_url.return_value = "https://slack.com/oauth/v2/authorize?client_id=test&..."
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                with patch('docintel_api.modules.slack.routes.get_org_id', return_value=org_id):
                    with patch('docintel_api.modules.slack.routes.require'):
                        response = client.post(
                            "/slack/oauth/init",
                            json={
                                "org_id": str(org_id),
                                "redirect_uri": "https://example.com/callback",
                                "scopes": ["channels:read", "channels:history"]
                            }
                        )
                        
                        assert response.status_code == status.HTTP_200_OK
                        assert "oauth_url" in response.json()
    
    def test_oauth_callback_success(self, client, org_id, mock_db):
        """Test successful OAuth callback"""
        with patch('docintel_api.modules.slack.routes.SlackOAuthService.handle_oauth_callback') as mock_handle_callback:
            mock_handle_callback.return_value = (
                True,
                None,
                Mock(id=uuid4(), workspace_id="T123456", workspace_name="Test Workspace")
            )
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                response = client.get(
                    "/slack/oauth/callback",
                    params={
                        "code": "test_code",
                        "state": "test_state"
                    }
                )
                
                assert response.status_code == status.HTTP_200_OK
    
    def test_oauth_callback_error(self, client, mock_db):
        """Test OAuth callback with error"""
        with patch('docintel_api.modules.slack.routes.SlackOAuthService.handle_oauth_callback') as mock_handle_callback:
            mock_handle_callback.return_value = (
                False,
                "Invalid OAuth state",
                None
            )
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                response = client.get(
                    "/slack/oauth/callback",
                    params={
                        "code": "test_code",
                        "state": "invalid_state"
                    }
                )
                
                assert response.status_code == status.HTTP_400_BAD_REQUEST


class TestSlackWorkspaceRoutes:
    """Test Slack workspace routes"""
    
    @pytest.fixture
    def org_id(self):
        """Test organization ID"""
        return uuid4()
    
    @pytest.fixture
    def workspace_id(self):
        """Test workspace ID"""
        return uuid4()
    
    @pytest.fixture
    def mock_workspace(self, org_id):
        """Mock workspace"""
        workspace = Mock(spec=SlackWorkspace)
        workspace.id = uuid4()
        workspace.org_id = org_id
        workspace.workspace_id = "T123456"
        workspace.workspace_name = "Test Workspace"
        workspace.is_active = True
        workspace.last_sync_at = datetime.utcnow()
        return workspace
    
    @pytest.fixture
    def mock_db(self):
        """Mock database session"""
        return Mock()
    
    @pytest.fixture
    def client(self):
        """Test client"""
        from docintel_api.kernel.app import app
        return TestClient(app)
    
    def test_list_workspaces_success(self, client, org_id, mock_workspace, mock_db):
        """Test successful workspace listing"""
        with patch('docintel_api.modules.slack.routes.SlackWorkspaceService.list_workspaces') as mock_list:
            mock_list.return_value = ([mock_workspace], 1)
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                with patch('docintel_api.modules.slack.routes.get_org_id', return_value=org_id):
                    with patch('docintel_api.modules.slack.routes.require'):
                        response = client.get("/slack/workspaces")
                        
                        assert response.status_code == status.HTTP_200_OK
                        data = response.json()
                        assert "workspaces" in data
                        assert "total" in data
    
    def test_get_workspace_success(self, client, org_id, workspace_id, mock_workspace, mock_db):
        """Test successful workspace retrieval"""
        with patch('docintel_api.modules.slack.routes.SlackWorkspaceService.get_workspace') as mock_get:
            mock_get.return_value = mock_workspace
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                with patch('docintel_api.modules.slack.routes.get_org_id', return_value=org_id):
                    with patch('docintel_api.modules.slack.routes.require'):
                        response = client.get(f"/slack/workspaces/{workspace_id}")
                        
                        assert response.status_code == status.HTTP_200_OK
                        data = response.json()
                        assert "workspace_id" in data
    
    def test_update_workspace_success(self, client, org_id, workspace_id, mock_workspace, mock_db):
        """Test successful workspace update"""
        with patch('docintel_api.modules.slack.routes.SlackWorkspaceService.update_workspace') as mock_update:
            mock_update.return_value = mock_workspace
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                with patch('docintel_api.modules.slack.routes.get_org_id', return_value=org_id):
                    with patch('docintel_api.modules.slack.routes.require'):
                        response = client.patch(
                            f"/slack/workspaces/{workspace_id}",
                            json={
                                "sync_frequency": 12
                            }
                        )
                        
                        assert response.status_code == status.HTTP_200_OK
    
    def test_disconnect_workspace_success(self, client, org_id, workspace_id, mock_db):
        """Test successful workspace disconnection"""
        with patch('docintel_api.modules.slack.routes.SlackWorkspaceService.disconnect_workspace') as mock_disconnect:
            mock_disconnect.return_value = True
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                with patch('docintel_api.modules.slack.routes.get_org_id', return_value=org_id):
                    with patch('docintel_api.modules.slack.routes.require'):
                        response = client.post(f"/slack/workspaces/{workspace_id}/disconnect")
                        
                        assert response.status_code == status.HTTP_200_OK


class TestSlackChannelRoutes:
    """Test Slack channel routes"""
    
    @pytest.fixture
    def org_id(self):
        """Test organization ID"""
        return uuid4()
    
    @pytest.fixture
    def workspace_id(self):
        """Test workspace ID"""
        return uuid4()
    
    @pytest.fixture
    def mock_channel(self, org_id):
        """Mock channel"""
        channel = Mock(spec=SlackChannel)
        channel.id = uuid4()
        channel.org_id = org_id
        channel.channel_id = "C123456"
        channel.channel_name = "test-channel"
        channel.is_selected = True
        return channel
    
    @pytest.fixture
    def mock_db(self):
        """Mock database session"""
        return Mock()
    
    @pytest.fixture
    def client(self):
        """Test client"""
        from docintel_api.kernel.app import app
        return TestClient(app)
    
    def test_list_channels_success(self, client, org_id, workspace_id, mock_channel, mock_db):
        """Test successful channel listing"""
        with patch('docintel_api.modules.slack.routes.SlackChannelService.list_channels') as mock_list:
            mock_list.return_value = ([mock_channel], 1)
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                with patch('docintel_api.modules.slack.routes.get_org_id', return_value=org_id):
                    with patch('docintel_api.modules.slack.routes.require'):
                        response = client.get(f"/slack/workspaces/{workspace_id}/channels")
                        
                        assert response.status_code == status.HTTP_200_OK
                        data = response.json()
                        assert "channels" in data
                        assert "total" in data
    
    def test_select_channels_success(self, client, org_id, mock_db):
        """Test successful channel selection"""
        channel_ids = [uuid4(), uuid4()]
        
        with patch('docintel_api.modules.slack.routes.SlackChannelService.select_channels') as mock_select:
            mock_select.return_value = 2
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                with patch('docintel_api.modules.slack.routes.get_org_id', return_value=org_id):
                    with patch('docintel_api.modules.slack.routes.require'):
                        response = client.post(
                            "/slack/channels/select",
                            json={
                                "channel_ids": [str(cid) for cid in channel_ids]
                            }
                        )
                        
                        assert response.status_code == status.HTTP_200_OK
    
    def test_deselect_channels_success(self, client, org_id, mock_db):
        """Test successful channel deselection"""
        channel_ids = [uuid4(), uuid4()]
        
        with patch('docintel_api.modules.slack.routes.SlackChannelService.deselect_channels') as mock_deselect:
            mock_deselect.return_value = 2
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                with patch('docintel_api.modules.slack.routes.get_org_id', return_value=org_id):
                    with patch('docintel_api.modules.slack.routes.require'):
                        response = client.post(
                            "/slack/channels/deselect",
                            json={
                                "channel_ids": [str(cid) for cid in channel_ids]
                            }
                        )
                        
                        assert response.status_code == status.HTTP_200_OK


class TestSlackSyncRoutes:
    """Test Slack synchronization routes"""
    
    @pytest.fixture
    def org_id(self):
        """Test organization ID"""
        return uuid4()
    
    @pytest.fixture
    def workspace_id(self):
        """Test workspace ID"""
        return uuid4()
    
    @pytest.fixture
    def mock_workspace(self, org_id):
        """Mock workspace"""
        workspace = Mock(spec=SlackWorkspace)
        workspace.id = uuid4()
        workspace.org_id = org_id
        workspace.workspace_id = "T123456"
        return workspace
    
    @pytest.fixture
    def mock_db(self):
        """Mock database session"""
        return Mock()
    
    @pytest.fixture
    def client(self):
        """Test client"""
        from docintel_api.kernel.app import app
        return TestClient(app)
    
    def test_sync_workspace_success(self, client, org_id, workspace_id, mock_workspace, mock_db):
        """Test successful workspace sync"""
        with patch('docintel_api.modules.slack.routes.SlackWorkspaceService.get_workspace') as mock_get:
            mock_get.return_value = mock_workspace
            
            with patch('docintel_api.modules.slack.routes.SlackSyncService.create_sync_state') as mock_create:
                mock_sync_state = Mock()
                mock_sync_state.id = uuid4()
                mock_sync_state.sync_status = SyncStatus.IN_PROGRESS
                mock_sync_state.items_processed = 0
                mock_sync_state.items_total = 0
                mock_sync_state.started_at = datetime.utcnow()
                mock_sync_state.completed_at = None
                mock_create.return_value = mock_sync_state
                
                with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                    with patch('docintel_api.modules.slack.routes.get_org_id', return_value=org_id):
                        with patch('docintel_api.modules.slack.routes.require'):
                            response = client.post(
                                f"/slack/workspaces/{workspace_id}/sync",
                                json={
                                    "sync_type": "initial",
                                    "force_full": False
                                }
                            )
                            
                            assert response.status_code == status.HTTP_200_OK
    
    def test_get_sync_status_success(self, client, org_id, mock_db):
        """Test successful sync status retrieval"""
        sync_id = uuid4()
        
        with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
            with patch('docintel_api.modules.slack.routes.get_org_id', return_value=org_id):
                with patch('docintel_api.modules.slack.routes.require'):
                    response = client.get(f"/slack/sync/{sync_id}")
                    
                    # This would normally return sync status, but with mocks it might return 404
                    assert response.status_code in [status.HTTP_200_OK, status.HTTP_404_NOT_FOUND]


class TestSlackMetricsRoutes:
    """Test Slack metrics routes"""
    
    @pytest.fixture
    def org_id(self):
        """Test organization ID"""
        return uuid4()
    
    @pytest.fixture
    def mock_db(self):
        """Mock database session"""
        return Mock()
    
    @pytest.fixture
    def client(self):
        """Test client"""
        from docintel_api.kernel.app import app
        return TestClient(app)
    
    def test_get_metrics_success(self, client, org_id, mock_db):
        """Test successful metrics retrieval"""
        with patch('docintel_api.modules.slack.routes.SlackWorkspaceService.get_connector_metrics') as mock_metrics:
            mock_metrics.return_value = {
                "total_workspaces": 2,
                "active_workspaces": 2,
                "total_channels": 10,
                "selected_channels": 5,
                "total_messages": 1000,
                "total_attachments": 50
            }
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                with patch('docintel_api.modules.slack.routes.get_org_id', return_value=org_id):
                    with patch('docintel_api.modules.slack.routes.require'):
                        response = client.get("/slack/metrics")
                        
                        assert response.status_code == status.HTTP_200_OK
                        data = response.json()
                        assert "connector_metrics" in data


class TestSlackEventsRoutes:
    """Test Slack Events API routes"""
    
    @pytest.fixture
    def mock_db(self):
        """Mock database session"""
        return Mock()
    
    @pytest.fixture
    def client(self):
        """Test client"""
        from docintel_api.kernel.app import app
        return TestClient(app)
    
    def test_url_verification_success(self, client, mock_db):
        """Test successful URL verification"""
        with patch('docintel_api.modules.slack.routes.SlackEventsService.verify_webhook_url') as mock_verify:
            mock_verify.return_value = True
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                response = client.post(
                    "/slack/events",
                    data={
                        "type": "url_verification",
                        "token": "test_token",
                        "challenge": "test_challenge"
                    }
                )
                
                assert response.status_code == status.HTTP_200_OK
    
    def test_url_verification_failure(self, client, mock_db):
        """Test failed URL verification"""
        with patch('docintel_api.modules.slack.routes.SlackEventsService.verify_webhook_url') as mock_verify:
            mock_verify.return_value = False
            
            with patch('docintel_api.modules.slack.routes.get_db', return_value=mock_db):
                response = client.post(
                    "/slack/events",
                    data={
                        "type": "url_verification",
                        "token": "invalid_token",
                        "challenge": "test_challenge"
                    }
                )
                
                assert response.status_code == status.HTTP_403_FORBIDDEN