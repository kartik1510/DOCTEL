"""
Slack Module - Slack MCP Connector Integration

This module provides comprehensive Slack integration including:
- OAuth 2.0 authentication and workspace connection
- Channel discovery and selection
- Message, thread, and file synchronization
- Real-time event processing via Slack Events API
- MCP tool integration for Slack operations
- AI Agent integration for knowledge retrieval
"""

from .routes import router as slack_router
from .models import (
    SlackWorkspace,
    SlackChannel, 
    SlackMessage,
    SlackThread,
    SlackAttachment,
    SlackUser,
    SlackSyncState
)

__all__ = [
    "slack_router",
    "SlackWorkspace",
    "SlackChannel",
    "SlackMessage", 
    "SlackThread",
    "SlackAttachment",
    "SlackUser",
    "SlackSyncState"
]