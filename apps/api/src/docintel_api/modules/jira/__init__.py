"""
Jira Module - Jira MCP Connector for DocIntel

Comprehensive integration with Jira for issue tracking, project management,
and knowledge retrieval through MCP tools and AI agent integration.
"""

from docintel_api.modules.jira.models import (
    JiraWorkspace,
    JiraProject,
    JiraBoard,
    JiraIssue,
    JiraComment,
    JiraAttachment,
    JiraWorklog,
    JiraUser,
    JiraSyncState,
)

from docintel_api.modules.jira.schemas import (
    JiraOAuthInitRequest,
    JiraOAuthTokenResponse,
    JiraWorkspaceResponse,
    JiraProjectResponse,
    JiraBoardResponse,
    JiraIssueResponse,
    JiraCommentResponse,
    JiraAttachmentResponse,
    JiraWorklogResponse,
    JiraSyncStatusResponse,
    JiraMetricsResponse,
    JiraSearchIssuesRequest,
    JiraSearchIssuesResponse,
)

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

__all__ = [
    # Models
    "JiraWorkspace",
    "JiraProject",
    "JiraBoard",
    "JiraIssue",
    "JiraComment",
    "JiraAttachment",
    "JiraWorklog",
    "JiraUser",
    "JiraSyncState",
    
    # Schemas
    "JiraOAuthInitRequest",
    "JiraOAuthTokenResponse",
    "JiraWorkspaceResponse",
    "JiraProjectResponse",
    "JiraBoardResponse",
    "JiraIssueResponse",
    "JiraCommentResponse",
    "JiraAttachmentResponse",
    "JiraWorklogResponse",
    "JiraSyncStatusResponse",
    "JiraMetricsResponse",
    "JiraSearchIssuesRequest",
    "JiraSearchIssuesResponse",
    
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
]