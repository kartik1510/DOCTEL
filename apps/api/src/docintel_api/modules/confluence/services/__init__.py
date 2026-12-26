"""
Confluence Services Package

Service modules for Confluence operations.
"""

from docintel_api.modules.confluence.services.confluence_oauth_service import (
    ConfluenceOAuthService,
    initialize_oauth,
    handle_oauth_callback,
    refresh_access_token,
)

from docintel_api.modules.confluence.services.confluence_api_service import (
    ConfluenceAPIService,
)

from docintel_api.modules.confluence.services.confluence_sync_service import (
    ConfluenceSyncService,
    start_initial_sync,
    start_incremental_sync,
    get_sync_status,
)

from docintel_api.modules.confluence.services.confluence_space_service import (
    ConfluenceSpaceService,
    discover_spaces,
    get_space_details,
)

from docintel_api.modules.confluence.services.confluence_page_service import (
    ConfluencePageService,
    search_pages,
    get_page_details,
    get_page_comments,
    get_page_attachments,
)

from docintel_api.modules.confluence.services.mcp_tools_service import (
    ConfluenceMCPToolsService,
    search_pages_mcp,
    read_page_mcp,
    read_space_mcp,
    search_documentation_mcp,
    download_attachment_mcp,
)

from docintel_api.modules.confluence.services.ai_agent_integration import (
    ConfluenceAIAgentIntegration,
    query_confluence_knowledge,
    get_page_citation,
    get_relevant_confluence_knowledge_for_agent,
)

from docintel_api.modules.confluence.services.confluence_webhook_service import (
    ConfluenceWebhookService,
    handle_webhook_event,
    register_webhook,
    unregister_webhook,
)

from docintel_api.modules.confluence.services.confluence_metrics_service import (
    ConfluenceMetricsService,
    get_connector_metrics,
    get_workspace_metrics,
    get_sync_metrics,
)

__all__ = [
    # OAuth Services
    "ConfluenceOAuthService",
    "initialize_oauth",
    "handle_oauth_callback",
    "refresh_access_token",
    
    # API Service
    "ConfluenceAPIService",
    
    # Sync Services
    "ConfluenceSyncService",
    "start_initial_sync",
    "start_incremental_sync",
    "get_sync_status",
    
    # Space Services
    "ConfluenceSpaceService",
    "discover_spaces",
    "get_space_details",
    
    # Page Services
    "ConfluencePageService",
    "search_pages",
    "get_page_details",
    "get_page_comments",
    "get_page_attachments",
    
    # MCP Tools
    "ConfluenceMCPToolsService",
    "search_pages_mcp",
    "read_page_mcp",
    "read_space_mcp",
    "search_documentation_mcp",
    "download_attachment_mcp",
    
    # AI Agent Integration
    "ConfluenceAIAgentIntegration",
    "query_confluence_knowledge",
    "get_page_citation",
    "get_relevant_confluence_knowledge_for_agent",
    
    # Webhook Services
    "ConfluenceWebhookService",
    "handle_webhook_event",
    "register_webhook",
    "unregister_webhook",
    
    # Metrics Services
    "ConfluenceMetricsService",
    "get_connector_metrics",
    "get_workspace_metrics",
    "get_sync_metrics",
]