"""
Slack AI Agent Integration - Enable AI agents to query Slack knowledge

Integration with the existing AI Agent Framework to allow agents to
search Slack knowledge, read discussions, and reference messages with citations.
"""

from typing import Optional, List, Dict, Any
from uuid import UUID
from datetime import datetime

from sqlalchemy.orm import Session
from sqlalchemy import select, and_, or_, func

from docintel_api.modules.slack.models import (
    SlackWorkspace, SlackChannel, SlackMessage, SlackUser, SlackAttachment
)
from docintel_api.modules.slack.schemas import (
    SlackKnowledgeQueryRequest, SlackKnowledgeResult, 
    SlackKnowledgeQueryResponse, SlackMessageCitation
)
from docintel_api.modules.slack.services import SlackMCPTools


class SlackAIAgentIntegration:
    """Integration with AI Agent Framework for Slack knowledge retrieval"""
    
    @staticmethod
    async def query_knowledge(
        db: Session,
        workspace_id: str,
        query: str,
        channel_ids: Optional[List[str]] = None,
        limit: int = 10,
        include_context: bool = True
    ) -> Dict[str, Any]:
        """
        Query Slack knowledge for AI agent
        
        This method searches for relevant Slack messages and returns
        formatted results that can be used by AI agents with citations.
        """
        import time
        
        start_time = time.time()
        
        try:
            # Get workspace
            workspace = db.execute(
                select(SlackWorkspace).where(
                    SlackWorkspace.workspace_id == workspace_id
                )
            ).scalar_one_or_none()
            
            if not workspace:
                return {
                    "error": "Workspace not found",
                    "query": query,
                    "results": [],
                    "total_found": 0
                }
            
            # Search for messages
            search_results = await SlackMCPTools.search_messages(
                db=db,
                workspace_id=workspace_id,
                query=query,
                channel_ids=channel_ids,
                limit=limit
            )
            
            if search_results.get("error"):
                return {
                    "error": search_results["error"],
                    "query": query,
                    "results": [],
                    "total_found": 0
                }
            
            # Format results for AI agent
            ai_results = []
            for result in search_results.get("results", []):
                # Get channel info
                channel = db.execute(
                    select(SlackChannel).where(
                        SlackChannel.channel_id == result["channel_id"]
                    )
                ).scalar_one_or_none()
                
                # Get detailed message info
                message = db.execute(
                    select(SlackMessage).where(
                        and_(
                            SlackMessage.message_id == result["message_id"],
                            SlackMessage.workspace_id == workspace.id
                        )
                    )
                ).scalar_one_or_none()
                
                # Calculate relevance score (simple keyword matching for now)
                relevance_score = SlackAIAgentIntegration._calculate_relevance_score(
                    query, result["text"]
                )
                
                # Build citations
                citations = [
                    f"slack:{workspace.workspace_id}:{channel.channel_id}:{result['message_id']}"
                ]
                
                # Get context if requested
                context = None
                if include_context and message:
                    context = SlackAIAgentIntegration._get_message_context(
                        db=db,
                        message=message,
                        workspace=workspace
                    )
                
                ai_result = SlackKnowledgeResult(
                    message_id=result["message_id"],
                    channel_id=result["channel_id"],
                    channel_name=channel.channel_name if channel else result["channel_id"],
                    user=result["user"],
                    text=result["text"],
                    timestamp=result["timestamp"],
                    permalink=result["permalink"],
                    relevance_score=relevance_score,
                    citations=citations,
                    context=context
                )
                
                ai_results.append(ai_result)
            
            search_time = (time.time() - start_time) * 1000  # Convert to milliseconds
            
            return SlackKnowledgeQueryResponse(
                query=query,
                results=ai_results,
                total_found=len(ai_results),
                search_time_ms=search_time,
                workspace_id=workspace_id
            ).dict()
            
        except Exception as e:
            return {
                "error": str(e),
                "query": query,
                "results": [],
                "total_found": 0,
                "search_time_ms": (time.time() - start_time) * 1000
            }
    
    @staticmethod
    def _calculate_relevance_score(query: str, text: str) -> float:
        """Calculate relevance score between query and text"""
        if not query or not text:
            return 0.0
        
        query_words = set(query.lower().split())
        text_words = set(text.lower().split())
        
        # Calculate Jaccard similarity
        if not text_words:
            return 0.0
        
        intersection = query_words.intersection(text_words)
        union = query_words.union(text_words)
        
        if not union:
            return 0.0
        
        jaccard_similarity = len(intersection) / len(union)
        
        return jaccard_similarity * 100  # Return as percentage
    
    @staticmethod
    def _get_message_context(
        db: Session,
        message: SlackMessage,
        workspace: SlackWorkspace
    ) -> Dict[str, Any]:
        """Get context around a message"""
        context = {
            "channel": None,
            "thread": None,
            "attachments": [],
            "user_details": None
        }
        
        # Get channel context
        channel = db.execute(
            select(SlackChannel).where(SlackChannel.id == message.channel_id)
        ).scalar_one_or_none()
        
        if channel:
            context["channel"] = {
                "id": channel.channel_id,
                "name": channel.channel_name,
                "type": channel.channel_type,
                "topic": channel.topic,
                "member_count": channel.member_count
            }
        
        # Get thread context
        from docintel_api.modules.slack.models import SlackThread
        thread = db.execute(
            select(SlackThread).where(
                SlackThread.parent_message_id == message.id
            )
        ).scalar_one_or_none()
        
        if thread:
            context["thread"] = {
                "thread_id": thread.thread_id,
                "reply_count": thread.reply_count,
                "reply_users_count": thread.reply_users_count
            }
        
        # Get attachments
        attachments = db.execute(
            select(SlackAttachment).where(
                SlackAttachment.message_id == message.id
            )
        ).scalars().all()
        
        for attachment in attachments:
            context["attachments"].append({
                "file_id": attachment.file_id,
                "filename": attachment.filename,
                "file_type": attachment.file_type,
                "size": attachment.file_size,
                "mimetype": attachment.mimetype
            })
        
        # Get user details
        if message.user_id:
            user = db.execute(
                select(SlackUser).where(SlackUser.id == message.user_id)
            ).scalar_one_or_none()
            
            if user:
                context["user_details"] = {
                    "id": user.slack_user_id,
                    "name": user.display_name or user.slack_username,
                    "real_name": user.real_name,
                    "email": user.email,
                    "is_bot": user.is_bot,
                    "is_admin": user.is_admin
                }
        
        return context
    
    @staticmethod
    def get_message_citation(
        db: Session,
        message_id: str,
        workspace_id: str
    ) -> Optional[SlackMessageCitation]:
        """Get citation for a specific message"""
        try:
            # Get workspace
            workspace = db.execute(
                select(SlackWorkspace).where(
                    SlackWorkspace.workspace_id == workspace_id
                )
            ).scalar_one_or_none()
            
            if not workspace:
                return None
            
            # Get message
            message = db.execute(
                select(SlackMessage).where(
                    and_(
                        SlackMessage.message_id == message_id,
                        SlackMessage.workspace_id == workspace.id
                    )
                )
            ).scalar_one_or_none()
            
            if not message:
                return None
            
            # Get channel
            channel = db.execute(
                select(SlackChannel).where(SlackChannel.id == message.channel_id)
            ).scalar_one_or_none()
            
            # Get user
            user = None
            if message.user_id:
                user = db.execute(
                    select(SlackUser).where(SlackUser.id == message.user_id)
                ).scalar_one_or_none()
            
            return SlackMessageCitation(
                message_id=message.message_id,
                channel_id=channel.channel_id if channel else None,
                channel_name=channel.channel_name if channel else None,
                message_text=message.text,
                user=user.display_name or user.slack_username if user else None,
                timestamp=message.timestamp,
                permalink=message.permalink
            )
            
        except Exception as e:
            print(f"Error getting message citation: {e}")
            return None
    
    @staticmethod
    def search_for_citations(
        db: Session,
        workspace_id: str,
        query: str,
        max_citations: int = 5
    ) -> List[SlackMessageCitation]:
        """Search for messages and return as citations"""
        try:
            # Search for messages
            search_results = await SlackMCPTools.search_messages(
                db=db,
                workspace_id=workspace_id,
                query=query,
                limit=max_citations
            )
            
            if search_results.get("error"):
                return []
            
            # Convert results to citations
            citations = []
            for result in search_results.get("results", []):
                citation = SlackMessageCitation(
                    message_id=result["message_id"],
                    channel_id=result["channel_id"],
                    channel_name=result["channel_name"],
                    message_text=result["text"],
                    user=result["user"]["name"] if result["user"] else None,
                    timestamp=result["timestamp"],
                    permalink=result["permalink"]
                )
                citations.append(citation)
            
            return citations
            
        except Exception as e:
            print(f"Error searching for citations: {e}")
            return []
    
    @staticmethod
    async def get_relevant_knowledge_for_agent(
        db: Session,
        workspace_id: str,
        agent_query: str,
        context: Optional[Dict[str, Any]] = None,
        max_results: int = 10
    ) -> Dict[str, Any]:
        """
        Get relevant knowledge from Slack for an AI agent
        
        This method is designed to be called by AI agents to retrieve
        relevant Slack knowledge with proper context and citations.
        """
        try:
            # Extract relevant parameters from context
            channel_ids = context.get("channel_ids") if context else None
            limit = context.get("limit", max_results) if context else max_results
            
            # Query knowledge
            knowledge_response = await SlackAIAgentIntegration.query_knowledge(
                db=db,
                workspace_id=workspace_id,
                query=agent_query,
                channel_ids=channel_ids,
                limit=limit,
                include_context=True
            )
            
            if knowledge_response.get("error"):
                return {
                    "success": False,
                    "error": knowledge_response["error"],
                    "agent_query": agent_query
                }
            
            # Format for agent consumption
            agent_knowledge = {
                "success": True,
                "agent_query": agent_query,
                "knowledge_found": knowledge_response["total_found"],
                "search_time_ms": knowledge_response["search_time_ms"],
                "workspace_id": knowledge_response["workspace_id"],
                "results": []
            }
            
            for result in knowledge_response["results"]:
                agent_result = {
                    "content": result["text"],
                    "source": {
                        "type": "slack_message",
                        "channel": result["channel_name"],
                        "timestamp": result["timestamp"],
                        "user": result["user"]["name"] if result["user"] else None
                    },
                    "relevance": result["relevance_score"],
                    "citations": result["citations"],
                    "context": result["context"] if result.get("context") else None,
                    "permalink": result["permalink"]
                }
                agent_knowledge["results"].append(agent_result)
            
            return agent_knowledge
            
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "agent_query": agent_query
            }
    
    @staticmethod
    def validate_workspace_access(db: Session, org_id: UUID, workspace_id: str) -> bool:
        """Validate that organization has access to workspace"""
        workspace = db.execute(
            select(SlackWorkspace).where(
                and_(
                    SlackWorkspace.workspace_id == workspace_id,
                    SlackWorkspace.org_id == org_id,
                    SlackWorkspace.is_active == True
                )
            )
        ).scalar_one_or_none()
        
        return workspace is not None
    
    @staticmethod
    def validate_channel_access(db: Session, org_id: UUID, workspace_id: str, channel_id: str) -> bool:
        """Validate that organization has access to channel"""
        workspace = db.execute(
            select(SlackWorkspace).where(
                and_(
                    SlackWorkspace.workspace_id == workspace_id,
                    SlackWorkspace.org_id == org_id,
                    SlackWorkspace.is_active == True
                )
            )
        ).scalar_one_or_none()
        
        if not workspace:
            return False
        
        channel = db.execute(
            select(SlackChannel).where(
                and_(
                    SlackChannel.workspace_id == workspace.id,
                    SlackChannel.channel_id == channel_id,
                    SlackChannel.is_selected == True
                )
            )
        ).scalar_one_or_none()
        
        return channel is not None