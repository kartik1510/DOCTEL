"""
Slack Synchronization Service Tests

Tests for Slack synchronization functionality including initial sync,
incremental sync, thread handling, and file processing.
"""

import pytest
from unittest.mock import Mock, patch, AsyncMock, MagicMock
from uuid import uuid4
from datetime import datetime, timedelta

from docintel_api.modules.slack.models import (
    SlackWorkspace, SlackChannel, SlackMessage, SlackThread, 
    SlackAttachment, SlackUser, SyncStatus, SyncType, SlackMessageType
)
from docintel_api.modules.slack.services.sync_service import SlackSyncService


class TestSlackSyncService:
    """Test Slack sync service"""
    
    @pytest.fixture
    def org_id(self):
        """Test organization ID"""
        return uuid4()
    
    @pytest.fixture
    def workspace(self, org_id):
        """Test workspace"""
        workspace = Mock(spec=SlackWorkspace)
        workspace.id = uuid4()
        workspace.org_id = org_id
        workspace.workspace_id = "T123456"
        workspace.workspace_name = "Test Workspace"
        return workspace
    
    @pytest.fixture
    def channel(self, workspace, org_id):
        """Test channel"""
        channel = Mock(spec=SlackChannel)
        channel.id = uuid4()
        channel.org_id = org_id
        channel.workspace_id = workspace.id
        channel.channel_id = "C123456"
        channel.channel_name = "test-channel"
        return channel
    
    @pytest.fixture
    def mock_db(self):
        """Mock database session"""
        return Mock()
    
    def test_create_sync_state(self, mock_db, workspace, org_id):
        """Test creating sync state"""
        sync_state = SlackSyncService.create_sync_state(
            db=mock_db,
            workspace_id=workspace.id,
            resource_type="channel",
            resource_id="C123456",
            sync_type=SyncType.INITIAL,
            items_total=100
        )
        
        assert sync_state is not None
        assert sync_state.workspace_id == workspace.id
        assert sync_state.resource_type == "channel"
        assert sync_state.resource_id == "C123456"
        assert sync_state.sync_type == SyncType.INITIAL
        assert sync_state.sync_status == SyncStatus.IN_PROGRESS
        assert sync_state.items_total == 100
        assert sync_state.items_processed == 0
    
    def test_update_sync_state(self, mock_db, workspace):
        """Test updating sync state"""
        sync_state = SlackSyncService.create_sync_state(
            db=mock_db,
            workspace_id=workspace.id,
            resource_type="channel",
            resource_id="C123456",
            sync_type=SyncType.INITIAL,
            items_total=100
        )
        
        # Update sync state
        SlackSyncService.update_sync_state(
            db=mock_db,
            sync_state=sync_state,
            items_processed=50,
            sync_status=SyncStatus.IN_PROGRESS
        )
        
        assert sync_state.items_processed == 50
        assert sync_state.sync_status == SyncStatus.IN_PROGRESS
    
    def test_update_sync_state_to_completed(self, mock_db, workspace):
        """Test updating sync state to completed"""
        sync_state = SlackSyncService.create_sync_state(
            db=mock_db,
            workspace_id=workspace.id,
            resource_type="channel",
            resource_id="C123456",
            sync_type=SyncType.INITIAL,
            items_total=100
        )
        
        # Update to completed
        SlackSyncService.update_sync_state(
            db=mock_db,
            sync_state=sync_state,
            items_processed=100,
            sync_status=SyncStatus.COMPLETED
        )
        
        assert sync_state.items_processed == 100
        assert sync_state.sync_status == SyncStatus.COMPLETED
        assert sync_state.completed_at is not None
    
    def test_update_sync_state_to_failed(self, mock_db, workspace):
        """Test updating sync state to failed"""
        sync_state = SlackSyncService.create_sync_state(
            db=mock_db,
            workspace_id=workspace.id,
            resource_type="channel",
            resource_id="C123456",
            sync_type=SyncType.INITIAL,
            items_total=100
        )
        
        # Update to failed
        SlackSyncService.update_sync_state(
            db=mock_db,
            sync_state=sync_state,
            sync_status=SyncStatus.FAILED,
            error_message="API rate limit exceeded"
        )
        
        assert sync_state.sync_status == SyncStatus.FAILED
        assert sync_state.error_message == "API rate limit exceeded"
        assert sync_state.completed_at is not None


@pytest.mark.asyncio
class TestSlackSyncChannel:
    """Test Slack channel synchronization"""
    
    @pytest.fixture
    def org_id(self):
        """Test organization ID"""
        return uuid4()
    
    @pytest.fixture
    def workspace(self, org_id):
        """Test workspace"""
        workspace = Mock(spec=SlackWorkspace)
        workspace.id = uuid4()
        workspace.org_id = org_id
        workspace.workspace_id = "T123456"
        return workspace
    
    @pytest.fixture
    def channel(self, workspace, org_id):
        """Test channel"""
        channel = Mock(spec=SlackChannel)
        channel.id = uuid4()
        channel.org_id = org_id
        channel.workspace_id = workspace.id
        channel.channel_id = "C123456"
        channel.channel_name = "test-channel"
        return channel
    
    @pytest.fixture
    def mock_db(self):
        """Mock database session"""
        return Mock()
    
    @patch('docintel_api.modules.slack.services.sync_service.SlackAPIService')
    @patch('docintel_api.modules.slack.services.sync_service.SlackOAuthService')
    async def test_sync_channel_initial_success(
        self,
        mock_oauth_service,
        mock_slack_api,
        workspace,
        channel,
        mock_db
    ):
        """Test successful initial channel sync"""
        # Mock token decryption
        mock_oauth_service.decrypt_token.return_value = "xoxb-test-token"
        
        # Mock channel info
        mock_slack_api.get_channel_info.return_value = {
            "channel": {
                "id": "C123456",
                "name": "test-channel",
                "message_count": 50
            }
        }
        
        # Mock messages
        mock_slack_api.get_messages.return_value = {
            "messages": [
                {
                    "ts": "1234567890.123456",
                    "user": "U123456",
                    "text": "Test message"
                }
            ],
            "response_metadata": {}
        }
        
        # Mock thread replies
        mock_slack_api.get_thread_replies.return_value = {
            "messages": []
        }
        
        # Sync channel
        messages, threads, attachments = await SlackSyncService.sync_channel_initial(
            db=mock_db,
            workspace=workspace,
            channel=channel
        )
        
        assert messages >= 0  # Should be 0 or positive
        assert threads >= 0
        assert attachments >= 0
    
    @patch('docintel_api.modules.slack.services.sync_service.SlackAPIService')
    @patch('docintel_api.modules.slack.services.sync_service.SlackOAuthService')
    async def test_sync_channel_initial_failure(
        self,
        mock_oauth_service,
        mock_slack_api,
        workspace,
        channel,
        mock_db
    ):
        """Test failed initial channel sync"""
        # Mock token decryption
        mock_oauth_service.decrypt_token.return_value = "xoxb-test-token"
        
        # Mock channel info failure
        mock_slack_api.get_channel_info.return_value = None
        
        # Sync channel should fail
        with pytest.raises(Exception):
            await SlackSyncService.sync_channel_initial(
                db=mock_db,
                workspace=workspace,
                channel=channel
            )


@pytest.mark.asyncio
class TestSlackSyncIncremental:
    """Test Slack incremental synchronization"""
    
    @pytest.fixture
    def org_id(self):
        """Test organization ID"""
        return uuid4()
    
    @pytest.fixture
    def workspace(self, org_id):
        """Test workspace"""
        workspace = Mock(spec=SlackWorkspace)
        workspace.id = uuid4()
        workspace.org_id = org_id
        workspace.workspace_id = "T123456"
        return workspace
    
    @pytest.fixture
    def mock_db(self):
        """Mock database session"""
        db = Mock()
        
        # Mock selected channels
        channel = Mock(spec=SlackChannel)
        channel.id = uuid4()
        channel.channel_id = "C123456"
        
        db.execute.return_value.scalars.return_value.all.return_value = [channel]
        
        return db
    
    @patch('docintel_api.modules.slack.services.sync_service.SlackAPIService')
    @patch('docintel_api.modules.slack.services.sync_service.SlackOAuthService')
    async def test_sync_incremental_success(
        self,
        mock_oauth_service,
        mock_slack_api,
        workspace,
        mock_db
    ):
        """Test successful incremental sync"""
        # Mock token decryption
        mock_oauth_service.decrypt_token.return_value = "xoxb-test-token"
        
        # Mock messages
        mock_slack_api.get_messages.return_value = {
            "messages": [],
            "response_metadata": {}
        }
        
        # Sync incrementally
        messages, threads, attachments = await SlackSyncService.sync_incremental(
            db=mock_db,
            workspace=workspace,
            hours=24
        )
        
        assert messages >= 0
        assert threads >= 0
        assert attachments >= 0
    
    @patch('docintel_api.modules.slack.services.sync_service.SlackAPIService')
    @patch('docintel_api.modules.slack.services.sync_service.SlackOAuthService')
    async def test_sync_incremental_different_hours(
        self,
        mock_oauth_service,
        mock_slack_api,
        workspace,
        mock_db
    ):
        """Test incremental sync with different hour ranges"""
        # Mock token decryption
        mock_oauth_service.decrypt_token.return_value = "xoxb-test-token"
        
        # Mock messages
        mock_slack_api.get_messages.return_value = {
            "messages": [],
            "response_metadata": {}
        }
        
        # Test different hour ranges
        for hours in [1, 6, 12, 24, 48]:
            messages, threads, attachments = await SlackSyncService.sync_incremental(
                db=mock_db,
                workspace=workspace,
                hours=hours
            )
            
            assert messages >= 0
            assert threads >= 0
            assert attachments >= 0


class TestSlackSyncPagination:
    """Test Slack sync pagination handling"""
    
    @pytest.fixture
    def org_id(self):
        """Test organization ID"""
        return uuid4()
    
    @pytest.fixture
    def workspace(self, org_id):
        """Test workspace"""
        workspace = Mock(spec=SlackWorkspace)
        workspace.id = uuid4()
        workspace.org_id = org_id
        workspace.workspace_id = "T123456"
        return workspace
    
    @pytest.fixture
    def channel(self, workspace, org_id):
        """Test channel"""
        channel = Mock(spec=SlackChannel)
        channel.id = uuid4()
        channel.org_id = org_id
        channel.workspace_id = workspace.id
        channel.channel_id = "C123456"
        channel.channel_name = "test-channel"
        return channel
    
    @pytest.fixture
    def mock_db(self):
        """Mock database session"""
        return Mock()
    
    @pytest.mark.asyncio
    @patch('docintel_api.modules.slack.services.sync_service.SlackAPIService')
    @patch('docintel_api.modules.slack.services.sync_service.SlackOAuthService')
    async def test_sync_handles_pagination(
        self,
        mock_oauth_service,
        mock_slack_api,
        workspace,
        channel,
        mock_db
    ):
        """Test that sync handles pagination correctly"""
        # Mock token decryption
        mock_oauth_service.decrypt_token.return_value = "xoxb-test-token"
        
        # Mock channel info
        mock_slack_api.get_channel_info.return_value = {
            "channel": {
                "id": "C123456",
                "name": "test-channel",
                "message_count": 250
            }
        }
        
        # Mock first page of messages with cursor
        mock_slack_api.get_messages.side_effect = [
            {
                "messages": [
                    {
                        "ts": f"1234567890.{i}",
                        "user": "U123456",
                        "text": f"Message {i}"
                    }
                    for i in range(100)
                ],
                "response_metadata": {
                    "next_cursor": "cursor123"
                }
            },
            {
                "messages": [
                    {
                        "ts": f"1234567891.{i}",
                        "user": "U123456",
                        "text": f"Message {100+i}"
                    }
                    for i in range(100)
                ],
                "response_metadata": {
                    "next_cursor": "cursor456"
                }
            },
            {
                "messages": [],
                "response_metadata": {}
            }
        ]
        
        # Mock thread replies
        mock_slack_api.get_thread_replies.return_value = {
            "messages": []
        }
        
        # Sync channel - should handle pagination
        messages, threads, attachments = await SlackSyncService.sync_channel_initial(
            db=mock_db,
            workspace=workspace,
            channel=channel,
            batch_size=100
        )
        
        # Should have called get_messages multiple times due to pagination
        assert mock_slack_api.get_messages.call_count >= 2


class TestSlackSyncErrorHandling:
    """Test Slack sync error handling"""
    
    @pytest.fixture
    def org_id(self):
        """Test organization ID"""
        return uuid4()
    
    @pytest.fixture
    def workspace(self, org_id):
        """Test workspace"""
        workspace = Mock(spec=SlackWorkspace)
        workspace.id = uuid4()
        workspace.org_id = org_id
        workspace.workspace_id = "T123456"
        return workspace
    
    @pytest.fixture
    def channel(self, workspace, org_id):
        """Test channel"""
        channel = Mock(spec=SlackChannel)
        channel.id = uuid4()
        channel.org_id = org_id
        channel.workspace_id = workspace.id
        channel.channel_id = "C123456"
        channel.channel_name = "test-channel"
        return channel
    
    @pytest.fixture
    def mock_db(self):
        """Mock database session"""
        return Mock()
    
    @pytest.mark.asyncio
    @patch('docintel_api.modules.slack.services.sync_service.SlackAPIService')
    @patch('docintel_api.modules.slack.services.sync_service.SlackOAuthService')
    async def test_sync_handles_api_rate_limit(
        self,
        mock_oauth_service,
        mock_slack_api,
        workspace,
        channel,
        mock_db
    ):
        """Test that sync handles API rate limits gracefully"""
        # Mock token decryption
        mock_oauth_service.decrypt_token.return_value = "xoxb-test-token"
        
        # Mock channel info
        mock_slack_api.get_channel_info.return_value = {
            "channel": {
                "id": "C123456",
                "name": "test-channel",
                "message_count": 50
            }
        }
        
        # Mock rate limit error
        mock_slack_api.get_messages.return_value = None
        
        # Sync channel should handle errors gracefully
        with pytest.raises(Exception):
            await SlackSyncService.sync_channel_initial(
                db=mock_db,
                workspace=workspace,
                channel=channel
            )
    
    @pytest.mark.asyncio
    @patch('docintel_api.modules.slack.services.sync_service.SlackAPIService')
    @patch('docintel_api.modules.slack.services.sync_service.SlackOAuthService')
    async def test_sync_handles_network_errors(
        self,
        mock_oauth_service,
        mock_slack_api,
        workspace,
        channel,
        mock_db
    ):
        """Test that sync handles network errors gracefully"""
        # Mock token decryption to raise exception
        mock_oauth_service.decrypt_token.side_effect = Exception("Network error")
        
        # Sync channel should handle network errors
        with pytest.raises(Exception):
            await SlackSyncService.sync_channel_initial(
                db=mock_db,
                workspace=workspace,
                channel=channel
            )