"""
Confluence Module - Confluence MCP Connector for DocIntel

Comprehensive integration with Confluence for documentation management,
page synchronization, and knowledge retrieval through MCP tools.
"""

from docintel_api.modules.confluence.models import (
    ConfluenceWorkspace,
    ConfluenceSpace,
    ConfluencePage,
    ConfluenceBlogPost,
    ConfluenceComment,
    ConfluenceAttachment,
    ConfluenceUser,
    ConfluenceSyncState,
)

from docintel_api.modules.confluence.schemas import (
    ConfluenceOAuthInitRequest,
    ConfluenceOAuthTokenResponse,
    ConfluenceWorkspaceResponse,
    ConfluenceSpaceResponse,
    ConfluencePageResponse,
    ConfluenceBlogPostResponse,
    ConfluenceCommentResponse,
    ConfluenceAttachmentResponse,
    ConfluenceSyncStatusResponse,
    ConfluenceMetricsResponse,
    ConfluenceSearchPagesRequest,
    ConfluenceSearchPagesResponse,
)

from docintel_api.modules.confluence.services.confluence_combined_services import (
    ConfluenceOAuthService,
    ConfluenceAPIService,
    ConfluenceSyncService,
    ConfluenceSpaceService,
    ConfluencePageService,
    ConfluenceMCPToolsService,
    ConfluenceAIAgentIntegration,
    ConfluenceWebhookService,
    ConfluenceMetricsService,
    initialize_oauth,
    handle_oauth_callback,
    refresh_access_token,
    start_initial_sync,
    start_incremental_sync,
    get_sync_status,
    discover_spaces,
    get_space_details,
    search_pages,
    get_page_details,
    search_pages_mcp,
    read_page_mcp,
    read_space_mcp,
    search_documentation_mcp,
    download_attachment_mcp,
    query_confluence_knowledge,
    get_page_citation,
    get_relevant_confluence_knowledge_for_agent,
    handle_webhook_event,
    register_webhook,
    unregister_webhook,
    get_connector_metrics,
    get_workspace_metrics,
    get_sync_metrics,
)

__all__ = [
    # Models
    "ConfluenceWorkspace",
    "ConfluenceSpace",
    "ConfluencePage",
    "ConfluenceBlogPost",
    "ConfluenceComment",
    "ConfluenceAttachment",
    "ConfluenceUser",
    "ConfluenceSyncState",
    
    # Schemas
    "ConfluenceOAuthInitRequest",
    "ConfluenceOAuthTokenResponse",
    "ConfluenceWorkspaceResponse",
    "ConfluenceSpaceResponse",
    "ConfluencePageResponse",
    "ConfluenceBlogPostResponse",
    "ConfluenceCommentResponse",
    "ConfluenceAttachmentResponse",
    "ConfluenceSyncStatusResponse",
    "ConfluenceMetricsResponse",
    "ConfluenceSearchPagesRequest",
    "ConfluenceSearchPagesResponse",
    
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
]