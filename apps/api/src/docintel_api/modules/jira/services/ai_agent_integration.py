"""
Jira AI Agent Integration - Knowledge retrieval and citations

Service for integrating Jira data with AI agent framework including
knowledge querying, citation generation, and context enrichment.
"""

from typing import Optional, List, Dict, Any
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import select, or_, and_, func

from docintel_api.modules.jira.models import (
    JiraWorkspace, JiraProject, JiraIssue, JiraComment,
    JiraIssueType, JiraStatus
)
from docintel_api.modules.jira.services.jira_issue_service import JiraIssueService


class JiraAIAgentIntegration:
    """Service for Jira AI agent integration"""
    
    def __init__(self, db: Session, workspace_id: UUID):
        self.db = db
        self.workspace_id = workspace_id
        self.workspace = self._get_workspace()
        self.issue_service = JiraIssueService(db, workspace_id)
    
    def _get_workspace(self) -> JiraWorkspace:
        """Get workspace record"""
        workspace = self.db.get(JiraWorkspace, self.workspace_id)
        if not workspace:
            raise ValueError("Workspace not found")
        return workspace
    
    async def query_jira_knowledge(
        self,
        query: str,
        project_keys: Optional[List[str]] = None,
        issue_types: Optional[List[str]] = None,
        time_range: Optional[str] = None,
        limit: int = 10,
        include_citations: bool = True
    ) -> Dict[str, Any]:
        """
        Query Jira knowledge base for AI agents
        
        Args:
            query: Natural language query
            project_keys: Filter by project keys
            issue_types: Filter by issue types
            time_range: Time range filter (e.g., "7d", "30d", "90d")
            limit: Maximum results
            include_citations: Include citation data
            
        Returns:
            Knowledge query results
        """
        # Build JQL query from natural language
        jql = self._convert_natural_language_to_jql(
            query, project_keys, issue_types, time_range
        )
        
        # Search issues
        search_result = await self.issue_service.search_issues(jql, max_results=limit)
        issues = search_result.get("issues", [])
        
        # Format results for AI consumption
        formatted_results = []
        citations = []
        
        for issue_data in issues:
            fields = issue_data.get("fields", {})
            issue_key = issue_data.get("key")
            
            # Extract relevant content
            content = self._extract_issue_content(fields)
            
            formatted_issue = {
                "key": issue_key,
                "id": issue_data.get("id"),
                "summary": fields.get("summary"),
                "content": content,
                "status": fields.get("status", {}).get("name"),
                "priority": fields.get("priority", {}).get("name"),
                "issue_type": fields.get("issuetype", {}).get("name"),
                "project": fields.get("project", {}).get("key"),
                "assignee": fields.get("assignee", {}).get("displayName"),
                "created": fields.get("created"),
                "updated": fields.get("updated"),
                "labels": fields.get("labels", []),
                "url": issue_data.get("self"),
                "relevance_score": self._calculate_relevance_score(query, fields)
            }
            
            formatted_results.append(formatted_issue)
            
            # Generate citation
            if include_citations:
                citations.append({
                    "key": issue_key,
                    "summary": fields.get("summary"),
                    "url": issue_data.get("self"),
                    "author": fields.get("reporter", {}).get("displayName"),
                    "created": fields.get("created"),
                    "snippet": self._generate_snippet(content, query)
                })
        
        # Sort by relevance
        formatted_results.sort(key=lambda x: x["relevance_score"], reverse=True)
        
        return {
            "query": query,
            "jql": jql,
            "total_results": search_result.get("total", 0),
            "results": formatted_results[:limit],
            "citations": citations if include_citations else None,
            "context": self._generate_query_context(formatted_results[:limit])
        }
    
    def _convert_natural_language_to_jql(
        self,
        query: str,
        project_keys: Optional[List[str]] = None,
        issue_types: Optional[List[str]] = None,
        time_range: Optional[str] = None
    ) -> str:
        """Convert natural language query to JQL"""
        jql_parts = []
        
        # Parse query for keywords
        query_lower = query.lower()
        
        # Extract project mentions
        if project_keys:
            project_filter = " OR ".join([f'project = "{key}"' for key in project_keys])
            jql_parts.append(f"({project_filter})")
        
        # Extract issue type mentions
        if issue_types:
            type_filter = " OR ".join([f'issuetype = "{t}"' for t in issue_types])
            jql_parts.append(f"({type_filter})")
        
        # Extract status mentions
        status_keywords = ["open", "closed", "in progress", "done", "blocked", "resolved"]
        for status in status_keywords:
            if status in query_lower:
                jql_parts.append(f'status = "{status.title()}"')
                break
        
        # Extract priority mentions
        priority_keywords = ["high", "medium", "low", "urgent", "critical"]
        for priority in priority_keywords:
            if priority in query_lower:
                jql_parts.append(f'priority = "{priority.title()}"')
                break
        
        # Text search
        if not any(kw in query_lower for kw in ["project=", "status=", "priority=", "type="]):
            # Search in summary and description
            jql_parts.append(f'text ~ "{query}"')
        
        # Time range filter
        if time_range:
            days_map = {
                "7d": 7,
                "30d": 30,
                "90d": 90,
                "1y": 365
            }
            days = days_map.get(time_range.lower(), 30)
            from datetime import datetime, timedelta
            date_threshold = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%d")
            jql_parts.append(f'updated >= "{date_threshold}"')
        
        base_jql = " AND ".join(jql_parts) if jql_parts else "ORDER BY updated DESC"
        return f"{base_jql} ORDER BY updated DESC"
    
    def _extract_issue_content(self, fields: Dict[str, Any]) -> str:
        """Extract relevant content from issue fields"""
        content_parts = []
        
        # Summary
        if fields.get("summary"):
            content_parts.append(f"Summary: {fields['summary']}")
        
        # Description
        if fields.get("description"):
            content_parts.append(f"Description: {fields['description']}")
        
        # Environment
        if fields.get("environment"):
            content_parts.append(f"Environment: {fields['environment']}")
        
        # Labels as context
        if fields.get("labels"):
            content_parts.append(f"Labels: {', '.join(fields['labels'])}")
        
        return "\n\n".join(content_parts)
    
    def _calculate_relevance_score(self, query: str, fields: Dict[str, Any]) -> float:
        """Calculate relevance score for issue"""
        query_lower = query.lower()
        score = 0.0
        
        # Summary match (highest weight)
        summary = fields.get("summary", "").lower()
        if query_lower in summary:
            score += 0.5
            # Bonus for exact word match
            score += summary.split().count(query_lower) * 0.1
        
        # Description match
        description = fields.get("description", "").lower()
        if query_lower in description:
            score += 0.3
        
        # Label matches
        labels = fields.get("labels", [])
        for label in labels:
            if query_lower in label.lower():
                score += 0.2
                break
        
        # Component matches
        components = fields.get("components", [])
        for component in components:
            if query_lower in component.get("name", "").lower():
                score += 0.1
                break
        
        # Recency bonus (more recent = higher score)
        if fields.get("updated"):
            from datetime import datetime, timedelta
            updated_date = datetime.fromisoformat(fields["updated"].replace('Z', '+00:00'))
            days_old = (datetime.utcnow() - updated_date).days
            if days_old < 7:
                score += 0.2
            elif days_old < 30:
                score += 0.1
        
        return min(score, 1.0)  # Cap at 1.0
    
    def _generate_snippet(self, content: str, query: str) -> str:
        """Generate snippet from content"""
        query_lower = query.lower()
        content_lower = content.lower()
        
        # Find query position
        query_pos = content_lower.find(query_lower)
        if query_pos == -1:
            # Return first 200 chars if query not found
            return content[:200] + "..." if len(content) > 200 else content
        
        # Extract context around query (100 chars before and after)
        start = max(0, query_pos - 100)
        end = min(len(content), query_pos + len(query) + 100)
        
        snippet = content[start:end]
        if start > 0:
            snippet = "..." + snippet
        if end < len(content):
            snippet = snippet + "..."
        
        return snippet
    
    def _generate_query_context(self, results: List[Dict[str, Any]]) -> str:
        """Generate contextual summary of results"""
        if not results:
            return "No relevant issues found."
        
        # Count by status
        status_counts = {}
        for result in results:
            status = result.get("status", "Unknown")
            status_counts[status] = status_counts.get(status, 0) + 1
        
        # Count by project
        project_counts = {}
        for result in results:
            project = result.get("project", "Unknown")
            project_counts[project] = project_counts.get(project, 0) + 1
        
        # Generate context
        context_parts = []
        
        if project_counts:
            projects_str = ", ".join([f"{p} ({c})" for p, c in project_counts.items()])
            context_parts.append(f"Found {len(results)} issues across projects: {projects_str}")
        
        if status_counts:
            statuses_str = ", ".join([f"{s} ({c})" for s, c in status_counts.items()])
            context_parts.append(f"Status distribution: {statuses_str}")
        
        return " | ".join(context_parts)
    
    async def get_issue_citation(
        self,
        issue_key: str,
        format: str = "markdown"
    ) -> Dict[str, Any]:
        """
        Generate citation for an issue
        
        Args:
            issue_key: Issue key
            format: Citation format (markdown, html, plain)
            
        Returns:
            Formatted citation
        """
        # Get issue from database
        issue = self.db.execute(
            select(JiraIssue).where(
                JiraIssue.workspace_id == self.workspace_id,
                JiraIssue.issue_key == issue_key
            )
        ).scalar_one_or_none()
        
        if not issue:
            return {
                "success": False,
                "error": f"Issue {issue_key} not found"
            }
        
        # Get project name
        project_name = "Unknown"
        if issue.project_id:
            project = self.db.get(JiraProject, issue.project_id)
            if project:
                project_name = project.project_name
        
        # Generate citation based on format
        if format == "markdown":
            citation = f"**[{issue.issue_key}]({issue.url}):** {issue.summary}"
            if issue.assignee_name:
                citation += f" (Assigned to: {issue.assignee_name})"
            if issue.updated_date:
                citation += f" - Updated: {issue.updated_date.strftime('%Y-%m-%d')}"
        
        elif format == "html":
            citation = f'<a href="{issue.url}"><strong>{issue.issue_key}</strong></a>: {issue.summary}'
            if issue.assignee_name:
                citation += f" (Assigned to: {issue.assignee_name})"
        
        else:  # plain
            citation = f"{issue.issue_key}: {issue.summary}"
            if issue.url:
                citation += f" ({issue.url})"
        
        return {
            "success": True,
            "citation": citation,
            "metadata": {
                "issue_key": issue.issue_key,
                "issue_id": str(issue.id),
                "project": project_name,
                "summary": issue.summary,
                "status": issue.status.value if issue.status else None,
                "priority": issue.priority.value if issue.priority else None,
                "assignee": issue.assignee_name,
                "reporter": issue.reporter_name,
                "created": issue.created_date.isoformat() if issue.created_date else None,
                "updated": issue.updated_date.isoformat() if issue.updated_date else None,
                "url": issue.url
            }
        }
    
    async def get_relevant_jira_knowledge_for_agent(
        self,
        agent_context: str,
        max_results: int = 5
    ) -> Dict[str, Any]:
        """
        Get relevant Jira knowledge optimized for AI agent consumption
        
        Args:
            agent_context: Agent's current context/question
            max_results: Maximum results to return
            
        Returns:
            Agent-optimized knowledge response
        """
        # Parse context for key terms
        key_terms = self._extract_key_terms(agent_context)
        
        # Search for relevant issues
        if not key_terms:
            return {
                "success": True,
                "context": agent_context,
                "results": [],
                "message": "No specific key terms found in context"
            }
        
        # Build search query
        search_query = " OR ".join([f'"{term}"' for term in key_terms[:3]])  # Use top 3 terms
        
        knowledge_result = await self.query_jira_knowledge(
            query=search_query,
            limit=max_results,
            include_citations=True
        )
        
        # Optimize for agent consumption
        optimized_results = []
        for result in knowledge_result.get("results", []):
            optimized_result = {
                "issue_key": result["key"],
                "summary": result["summary"],
                "status": result["status"],
                "priority": result["priority"],
                "relevance": result["relevance_score"],
                "quick_answer": self._extract_quick_answer(result["content"], agent_context),
                "url": result["url"],
                "follow_up_questions": self._generate_follow_up_questions(result)
            }
            optimized_results.append(optimized_result)
        
        return {
            "success": True,
            "context": agent_context,
            "key_terms_identified": key_terms,
            "results": optimized_results,
            "context_summary": knowledge_result.get("context"),
            "total_available": knowledge_result.get("total_results")
        }
    
    def _extract_key_terms(self, text: str) -> List[str]:
        """Extract key terms from text"""
        # Simple extraction - in production, use NLP
        words = text.lower().split()
        
        # Filter out common words
        stop_words = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
            "have", "has", "had", "do", "does", "did", "will", "would", "could",
            "should", "may", "might", "must", "shall", "can", "to", "of", "in",
            "for", "on", "with", "at", "by", "from", "as", "into", "through",
            "during", "before", "after", "above", "below", "between", "under",
            "again", "further", "then", "once", "here", "there", "when", "where",
            "why", "how", "all", "each", "few", "more", "most", "other", "some",
            "such", "no", "nor", "not", "only", "own", "same", "so", "than",
            "too", "very", "just", "and", "but", "if", "or", "because", "as",
            "until", "while", "of", "at", "by", "for", "with", "about", "against",
            "between", "into", "through", "during", "before", "after", "above",
            "below", "to", "from", "up", "down", "in", "out", "on", "off", "over",
            "under", "again", "further", "then", "once"
        }
        
        key_terms = [word for word in words if len(word) > 3 and word not in stop_words]
        
        # Return unique terms, limited to top 5
        return list(dict.fromkeys(key_terms))[:5]
    
    def _extract_quick_answer(self, content: str, context: str) -> str:
        """Extract quick answer from content"""
        # Look for sentences that might contain the answer
        sentences = content.split('.')
        
        # Score sentences based on context overlap
        context_words = set(context.lower().split())
        
        best_sentence = ""
        best_score = 0
        
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            
            sentence_words = set(sentence.lower().split())
            overlap = len(context_words & sentence_words)
            
            if overlap > best_score and len(sentence) < 200:  # Prefer concise sentences
                best_score = overlap
                best_sentence = sentence
        
        return best_sentence if best_sentence else content[:200]
    
    def _generate_follow_up_questions(self, issue: Dict[str, Any]) -> List[str]:
        """Generate follow-up questions based on issue"""
        questions = []
        
        if issue.get("status") not in ["Done", "Closed", "Resolved"]:
            questions.append(f"What is blocking {issue['key']} from completion?")
        
        if issue.get("assignee"):
            questions.append(f"What is {issue['assignee']} working on related to {issue['key']}?")
        
        if issue.get("labels"):
            questions.append(f"What other issues are tagged with {issue['labels'][0]}?")
        
        questions.append(f"What are the sub-tasks for {issue['key']}?")
        
        return questions[:3]  # Return top 3


# Convenience functions
async def query_jira_knowledge(db: Session, workspace_id: UUID, **kwargs) -> Dict[str, Any]:
    """Query Jira knowledge"""
    service = JiraAIAgentIntegration(db, workspace_id)
    return await service.query_jira_knowledge(**kwargs)


async def get_issue_citation(db: Session, workspace_id: UUID, issue_key: str, **kwargs) -> Dict[str, Any]:
    """Get issue citation"""
    service = JiraAIAgentIntegration(db, workspace_id)
    return await service.get_issue_citation(issue_key, **kwargs)


async def get_relevant_jira_knowledge_for_agent(db: Session, workspace_id: UUID, agent_context: str, **kwargs) -> Dict[str, Any]:
    """Get relevant knowledge for agent"""
    service = JiraAIAgentIntegration(db, workspace_id)
    return await service.get_relevant_jira_knowledge_for_agent(agent_context, **kwargs)