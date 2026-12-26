"""
Jira Services Package

Service modules for Jira operations.
"""

from docintel_api.modules.jira.services.jira_oauth_service import (
    JiraOAuthService,
    initialize_oauth,
    handle_oauth_callback,
    refresh_access_token,
)

from docintel_api.modules.jira.services.jira_api_service import (
    JiraAPIService,
)

from docintel_api.modules.jira.services.jira_sync_service import (
    JiraSyncService,
    start_initial_sync,
    start_incremental_sync,
    get_sync_status,
)

from docintel_api.modules.jira.services.jira_project_service import (
    JiraProjectService,
    discover_projects,
    get_project_details,
)

from docintel_api.modules.jira.services.jira_board_service import (
    JiraBoardService,
    discover_boards,
    get_board_details,
)

from docintel_api.modules.jira.services.jira_issue_service import (
    JiraIssueService,
    search_issues,
    get_issue_details,
    get_issue_comments,
    get_issue_attachments,
    get_issue_worklogs,
)

from docintel_api.modules.jira.services.mcp_tools_service import (
    JiraMCPToolsService,
    search_issues_mcp,
    read_issue_mcp,
    read_comments_mcp,
    search_projects_mcp,
    list_boards_mcp,
)

from docintel_api.modules.jira.services.ai_agent_integration import (
    JiraAIAgentIntegration,
    query_jira_knowledge,
    get_issue_citation,
    get_relevant_jira_knowledge_for_agent,
)

from docintel_api.modules.jira.services.jira_webhook_service import (
    JiraWebhookService,
    handle_webhook_event,
    register_webhook,
    unregister_webhook,
)

from docintel_api.modules.jira.services.jira_metrics_service import (
    JiraMetricsService,
    get_connector_metrics,
    get_workspace_metrics,
    get_sync_metrics,
)

__all__ = [
    # OAuth Services
    "JiraOAuthService",
    "initialize_oauth",
    "handle_oauth_callback",
    "refresh_access_token",
    
    # API Service
    "JiraAPIService",
    
    # Sync Services
    "JiraSyncService",
    "start_initial_sync",
    "start_incremental_sync",
    "get_sync_status",
    
    # Project Services
    "JiraProjectService",
    "discover_projects",
    "get_project_details",
    
    # Board Services
    "JiraBoardService",
    "discover_boards",
    "get_board_details",
    
    # Issue Services
    "JiraIssueService",
    "search_issues",
    "get_issue_details",
    "get_issue_comments",
    "get_issue_attachments",
    "get_issue_worklogs",
    
    # MCP Tools
    "JiraMCPToolsService",
    "search_issues_mcp",
    "read_issue_mcp",
    "read_comments_mcp",
    "search_projects_mcp",
    "list_boards_mcp",
    
    # AI Agent Integration
    "JiraAIAgentIntegration",
    "query_jira_knowledge",
    "get_issue_citation",
    "get_relevant_jira_knowledge_for_agent",
    
    # Webhook Services
    "JiraWebhookService",
    "handle_webhook_event",
    "register_webhook",
    "unregister_webhook",
    
    # Metrics Services
    "JiraMetricsService",
    "get_connector_metrics",
    "get_workspace_metrics",
    "get_sync_metrics",
]