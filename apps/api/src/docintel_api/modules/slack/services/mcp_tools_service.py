"""
Slack MCP Tools - Model Context Protocol tools for Slack integration

MCP tools that expose Slack functionality to AI agents and other systems.
"""

from typing import Optional, List, Dict, Any
from uuid import UUID

from docintel_api.modules.slack.models import (
    SlackWorkspace, SlackChannel, SlackMessage, SlackAttachment, SlackUser
)
from docintel_api.modules.slack.schemas import (
    SlackMCPReadChannelRequest, SlackMCPSearchMessagesRequest,
    SlackMCPReadThreadRequest, SlackMCPDownloadAttachmentRequest,
    SlackMCPListChannelsRequest, SlackMCPSearchConversationsRequest
)
from docintel_api.modules.slack.services import (
    SlackAPIService, SlackOAuthService, SlackChannelService, SlackUserService
)


class SlackMCPTools:
    """MCP tools for Slack integration"""
    
    @staticmethod
    async def read_channel(
        db,
        workspace_id: str,
        channel_id: str,
        limit: int = 100,
        include_threads: bool = True
    ) -> Dict[str, Any]:
        """MCP tool: Read channel messages"""
        try:
            # Get workspace
            workspace = db.execute(
                select(SlackWorkspace).where(
                    SlackWorkspace.workspace_id == workspace_id
                )
            ).scalar_one_or_none()
            
            if not workspace:
                return {"error": "Workspace not found"}
            
            # Get channel
            channel = db.execute(
                select(SlackChannel).where(
                    and_(
                        SlackChannel.workspace_id == workspace.id,
                        SlackChannel.channel_id == channel_id
                    )
                )
            ).scalar_one_or_none()
            
            if not channel:
                return {"error": "Channel not found"}
            
            # Decrypt access token
            access_token = SlackOAuthService.decrypt_token(workspace.access_token)
            
            # Get messages from Slack API
            messages_data = await SlackAPIService.get_messages(
                access_token=access_token,
                channel_id=channel_id,
                limit=limit
            )
            
            if not messages_data:
                return {
                    "channel_id": channel_id,
                    "channel_name": channel.channel_name,
                    "messages": []
                }
            
            # Process messages
            messages = []
            for msg_data in messages_data.get("messages", []):
                message_info = {
                    "message_id": msg_data.get("ts"),
                    "user_id": msg_data.get("user"),
                    "text": msg_data.get("text"),
                    "timestamp": msg_data.get("ts"),
                    "reactions": msg_data.get("reactions", []),
                    "attachments": len(msg_data.get("attachments", [])),
                    "files": len(msg_data.get("files", []))
                }
                
                # Get user info
                if msg_data.get("user"):
                    user = SlackUserService.get_user_by_slack_id(
                        db=db,
                        org_id=workspace.org_id,
                        workspace_id=workspace.id,
                        slack_user_id=msg_data["user"]
                    )
                    if user:
                        message_info["user"] = {
                            "id": user.slack_user_id,
                            "name": user.display_name or user.slack_username,
                            "email": user.email
                        }
                
                # Get thread replies if requested
                if include_threads and msg_data.get("thread_ts"):
                    thread_replies = await SlackAPIService.get_thread_replies(
                        access_token=access_token,
                        channel_id=channel_id,
                        thread_ts=msg_data["thread_ts"],
                        limit=10
                    )
                    
                    if thread_replies and thread_replies.get("messages"):
                        message_info["thread_replies"] = [
                            {
                                "message_id": reply.get("ts"),
                                "user_id": reply.get("user"),
                                "text": reply.get("text"),
                                "timestamp": reply.get("ts")
                            }
                            for reply in thread_replies["messages"][1:]  # Skip parent
                        ]
                
                messages.append(message_info)
            
            return {
                "channel_id": channel_id,
                "channel_name": channel.channel_name,
                "channel_type": channel.channel_type,
                "total_messages": len(messages),
                "messages": messages
            }
            
        except Exception as e:
            return {"error": str(e)}
    
    @staticmethod
    async def search_messages(
        db,
        workspace_id: str,
        query: str,
        channel_ids: Optional[List[str]] = None,
        limit: int = 50,
        user_ids: Optional[List[str]] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None
    ) -> Dict[str, Any]:
        """MCP tool: Search messages in workspace"""
        try:
            # Get workspace
            workspace = db.execute(
                select(SlackWorkspace).where(
                    SlackWorkspace.workspace_id == workspace_id
                )
            ).scalar_one_or_none()
            
            if not workspace:
                return {"error": "Workspace not found"}
            
            # Search in database for indexed messages
            from sqlalchemy import or_, and_
            
            query_filter = and_(
                SlackMessage.workspace_id == workspace.id,
                SlackMessage.org_id == workspace.org_id
            )
            
            # Build search conditions
            search_conditions = []
            
            if query:
                search_pattern = f"%{query}%"
                search_conditions.append(SlackMessage.text.ilike(search_pattern))
            
            if user_ids:
                # Get user IDs from database
                user_records = db.execute(
                    select(SlackUser.id).where(
                        and_(
                            SlackUser.workspace_id == workspace.id,
                            SlackUser.slack_user_id.in_(user_ids)
                        )
                    )
                ).scalars().all()
                
                if user_records:
                    search_conditions.append(SlackMessage.user_id.in_(user_records))
            
            if channel_ids:
                # Get channel IDs from database
                channel_records = db.execute(
                    select(SlackChannel.id).where(
                        and_(
                            SlackChannel.workspace_id == workspace.id,
                            SlackChannel.channel_id.in_(channel_ids)
                        )
                    )
                ).scalars().all()
                
                if channel_records:
                    search_conditions.append(SlackMessage.channel_id.in_(channel_records))
            
            if search_conditions:
                query_filter = and_(query_filter, or_(*search_conditions))
            
            # Execute search
            messages = db.execute(
                select(SlackMessage)
                .where(query_filter)
                .order_by(SlackMessage.created_at.desc())
                .limit(limit)
            ).scalars().all()
            
            # Format results
            results = []
            for message in messages:
                # Get channel info
                channel = db.execute(
                    select(SlackChannel).where(SlackChannel.id == message.channel_id)
                ).scalar_one_or_none()
                
                # Get user info
                user = None
                if message.user_id:
                    user = db.execute(
                        select(SlackUser).where(SlackUser.id == message.user_id)
                    ).scalar_one_or_none()
                
                result = {
                    "message_id": message.message_id,
                    "channel_id": channel.channel_id if channel else None,
                    "channel_name": channel.channel_name if channel else None,
                    "user": {
                        "id": user.slack_user_id if user else None,
                        "name": user.display_name or user.slack_username if user else None
                    } if user else None,
                    "text": message.text,
                    "timestamp": message.timestamp,
                    "created_at": message.created_at.isoformat() if message.created_at else None,
                    "permalink": message.permalink
                }
                
                results.append(result)
            
            return {
                "query": query,
                "total_results": len(results),
                "results": results
            }
            
        except Exception as e:
            return {"error": str(e)}
    
    @staticmethod
    async def read_thread(
        db,
        workspace_id: str,
        channel_id: str,
        thread_id: str
    ) -> Dict[str, Any]:
        """MCP tool: Read thread replies"""
        try:
            # Get workspace
            workspace = db.execute(
                select(SlackWorkspace).where(
                    SlackWorkspace.workspace_id == workspace_id
                )
            ).scalar_one_or_none()
            
            if not workspace:
                return {"error": "Workspace not found"}
            
            # Decrypt access token
            access_token = SlackOAuthService.decrypt_token(workspace.access_token)
            
            # Get thread replies
            thread_data = await SlackAPIService.get_thread_replies(
                access_token=access_token,
                channel_id=channel_id,
                thread_ts=thread_id
            )
            
            if not thread_data or not thread_data.get("messages"):
                return {
                    "thread_id": thread_id,
                    "channel_id": channel_id,
                    "replies": []
                }
            
            # Process thread messages
            messages = []
            for msg_data in thread_data["messages"]:
                # Get user info
                user = None
                if msg_data.get("user"):
                    user = SlackUserService.get_user_by_slack_id(
                        db=db,
                        org_id=workspace.org_id,
                        workspace_id=workspace.id,
                        slack_user_id=msg_data["user"]
                    )
                
                message_info = {
                    "message_id": msg_data.get("ts"),
                    "user": {
                        "id": user.slack_user_id if user else None,
                        "name": user.display_name or user.slack_username if user else None
                    } if user else None,
                    "text": msg_data.get("text"),
                    "timestamp": msg_data.get("ts"),
                    "is_parent": msg_data.get("ts") == thread_id
                }
                
                messages.append(message_info)
            
            return {
                "thread_id": thread_id,
                "channel_id": channel_id,
                "total_replies": len(messages),
                "messages": messages
            }
            
        except Exception as e:
            return {"error": str(e)}
    
    @staticmethod
    async def download_attachment(
        db,
        workspace_id: str,
        file_id: str
    ) -> Dict[str, Any]:
        """MCP tool: Download file attachment"""
        try:
            # Get workspace
            workspace = db.execute(
                select(SlackWorkspace).where(
                    SlackWorkspace.workspace_id == workspace_id
                )
            ).scalar_one_or_none()
            
            if not workspace:
                return {"error": "Workspace not found"}
            
            # Get attachment from database
            attachment = db.execute(
                select(SlackAttachment).where(
                    and_(
                        SlackAttachment.workspace_id == workspace.id,
                        SlackAttachment.file_id == file_id
                    )
                )
            ).scalar_one_or_none()
            
            if not attachment:
                return {"error": "Attachment not found"}
            
            # Decrypt access token
            access_token = SlackOAuthService.decrypt_token(workspace.access_token)
            
            # Download file
            file_content = await SlackAPIService.download_file(
                access_token=access_token,
                file_url=attachment.file_url
            )
            
            if not file_content:
                return {"error": "Failed to download file"}
            
            # Get channel info
            channel = db.execute(
                select(SlackChannel).where(SlackChannel.id == attachment.channel_id)
            ).scalar_one_or_none()
            
            return {
                "file_id": attachment.file_id,
                "filename": attachment.filename,
                "file_type": attachment.file_type,
                "file_size": attachment.file_size,
                "mimetype": attachment.mimetype,
                "channel_id": channel.channel_id if channel else None,
                "channel_name": channel.channel_name if channel else None,
                "content": file_content,
                "document_id": str(attachment.document_id) if attachment.document_id else None
            }
            
        except Exception as e:
            return {"error": str(e)}
    
    @staticmethod
    async def list_channels(
        db,
        workspace_id: str,
        channel_type: Optional[str] = None,
        include_archived: bool = False,
        limit: int = 100
    ) -> Dict[str, Any]:
        """MCP tool: List channels in workspace"""
        try:
            # Get workspace
            workspace = db.execute(
                select(SlackWorkspace).where(
                    SlackWorkspace.workspace_id == workspace_id
                )
            ).scalar_one_or_none()
            
            if not workspace:
                return {"error": "Workspace not found"}
            
            # Get channels from database
            query = select(SlackChannel).where(
                and_(
                    SlackChannel.workspace_id == workspace.id,
                    SlackChannel.is_archived == include_archived
                )
            )
            
            if channel_type:
                from docintel_api.modules.slack.models import SlackChannelType
                query = query.where(SlackChannel.channel_type == SlackChannelType(channel_type))
            
            channels = db.execute(
                query.order_by(SlackChannel.channel_name.asc()).limit(limit)
            ).scalars().all()
            
            # Format results
            results = []
            for channel in channels:
                results.append({
                    "channel_id": channel.channel_id,
                    "channel_name": channel.channel_name,
                    "channel_type": channel.channel_type,
                    "topic": channel.topic,
                    "purpose": channel.purpose,
                    "member_count": channel.member_count,
                    "is_selected": channel.is_selected,
                    "is_archived": channel.is_archived,
                    "is_private": channel.is_private
                })
            
            return {
                "workspace_id": workspace_id,
                "total_channels": len(results),
                "channels": results
            }
            
        except Exception as e:
            return {"error": str(e)}
    
    @staticmethod
    async def search_conversations(
        db,
        workspace_id: str,
        query: str,
        limit: int = 50
    ) -> Dict[str, Any]:
        """MCP tool: Search conversations using Slack search API"""
        try:
            # Get workspace
            workspace = db.execute(
                select(SlackWorkspace).where(
                    SlackWorkspace.workspace_id == workspace_id
                )
            ).scalar_one_or_none()
            
            if not workspace:
                return {"error": "Workspace not found"}
            
            # Decrypt access token
            access_token = SlackOAuthService.decrypt_token(workspace.access_token)
            
            # Search conversations using Slack API
            search_results = await SlackAPIService.get_conversations(
                access_token=access_token,
                user_id="",
                query=query,
                limit=limit
            )
            
            if not search_results:
                return {
                    "query": query,
                    "total_results": 0,
                    "results": []
                }
            
            # Get messages from search results
            messages = search_results.get("messages", {}).get("matches", [])
            
            # Format results
            results = []
            for msg_data in messages:
                # Get channel info
                channel = db.execute(
                    select(SlackChannel).where(
                        SlackChannel.channel_id == msg_data.get("channel", {}).get("id")
                    )
                ).scalar_one_or_none()
                
                result = {
                    "message_id": msg_data.get("ts"),
                    "channel_id": channel.channel_id if channel else None,
                    "channel_name": channel.channel_name if channel else None,
                    "user_id": msg_data.get("user"),
                    "text": msg_data.get("text"),
                    "timestamp": msg_data.get("ts"),
                    "permalink": msg_data.get("permalink"),
                    "score": msg_data.get("score", 0.0)
                }
                
                results.append(result)
            
            return {
                "query": query,
                "total_results": len(results),
                "results": results
            }
            
        except Exception as e:
            return {"error": str(e)}


# Import required modules
from sqlalchemy import select, and_, or_