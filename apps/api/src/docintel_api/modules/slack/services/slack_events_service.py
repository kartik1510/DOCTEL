"""
Slack Events Service - Real-time event processing

Service for handling Slack Events API webhooks and real-time event processing.
"""

import os
from typing import Optional, Dict, Any
from uuid import UUID
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import select, and_, func
import hashlib

from docintel_api.modules.slack.models import (
    SlackWorkspace, SlackChannel, SlackMessage, SlackThread,
    SlackAttachment, SlackUser
)
from docintel_api.modules.slack.schemas import (
    SlackEvent, SlackMessageEvent, SlackFileEvent, SlackAppMentionEvent,
    SlackEventVerificationRequest, SlackEventCallbackRequest
)
from docintel_api.modules.slack.services import (
    SlackAPIService, SlackOAuthService, SlackUserService
)
from docintel_api.modules.audit.service import emit_audit_log


# Verification token from Slack app settings
SLACK_VERIFICATION_TOKEN = os.getenv("SLACK_VERIFICATION_TOKEN", "")


class SlackEventsService:
    """Service for handling Slack Events API webhooks"""
    
    @staticmethod
    def verify_webhook_url(request: SlackEventVerificationRequest) -> bool:
        """Verify webhook URL ownership"""
        return request.token == SLACK_VERIFICATION_TOKEN
    
    @staticmethod
    async def handle_event_callback(
        db: Session,
        request: SlackEventCallbackRequest
    ) -> bool:
        """Handle event callback from Slack"""
        try:
            # Verify token
            if request.token != SLACK_VERIFICATION_TOKEN:
                return False
            
            # Get workspace
            workspace = db.execute(
                select(SlackWorkspace).where(
                    SlackWorkspace.workspace_id == request.team_id
                )
            ).scalar_one_or_none()
            
            if not workspace:
                print(f"Workspace not found for team_id: {request.team_id}")
                return False
            
            # Decrypt access token
            access_token = SlackOAuthService.decrypt_token(workspace.access_token)
            
            # Process event based on type
            event = request.event
            
            if event.type == "message":
                await SlackEventsService._handle_message_event(
                    db=db,
                    workspace=workspace,
                    event=event,
                    access_token=access_token
                )
            elif event.type == "file_created":
                await SlackEventsService._handle_file_event(
                    db=db,
                    workspace=workspace,
                    event=event,
                    access_token=access_token
                )
            elif event.type == "file_shared":
                await SlackEventsService._handle_file_event(
                    db=db,
                    workspace=workspace,
                    event=event,
                    access_token=access_token
                )
            elif event.type == "app_mention":
                await SlackEventsService._handle_app_mention_event(
                    db=db,
                    workspace=workspace,
                    event=event
                )
            else:
                print(f"Unhandled event type: {event.type}")
            
            return True
            
        except Exception as e:
            print(f"Error handling event callback: {e}")
            return False
    
    @staticmethod
    async def _handle_message_event(
        db: Session,
        workspace: SlackWorkspace,
        event: SlackMessageEvent,
        access_token: str
    ):
        """Handle message creation/update event"""
        try:
            # Skip message changes and deletions
            if event.subtype in ["message_changed", "message_deleted"]:
                return
            
            # Get channel
            channel = db.execute(
                select(SlackChannel).where(
                    and_(
                        SlackChannel.workspace_id == workspace.id,
                        SlackChannel.channel_id == event.channel
                    )
                )
            ).scalar_one_or_none()
            
            if not channel:
                return
            
            # Process message
            from docintel_api.modules.slack.services.sync_service import SlackSyncService
            
            message_data = {
                "ts": event.ts,
                "user": event.user,
                "text": event.text,
                "files": event.files,
                "attachments": event.attachments,
                "thread_ts": event.thread_ts
            }
            
            await SlackSyncService._sync_message(
                db=db,
                workspace=workspace,
                channel=channel,
                message_data=message_data,
                access_token=access_token
            )
            
            # Update channel last message timestamp
            channel.last_message_at = datetime.utcnow()
            channel.updated_at = datetime.utcnow()
            db.commit()
            
        except Exception as e:
            print(f"Error handling message event: {e}")
    
    @staticmethod
    async def _handle_file_event(
        db: Session,
        workspace: SlackWorkspace,
        event: SlackFileEvent,
        access_token: str
    ):
        """Handle file creation/sharing event"""
        try:
            # Get file info
            file_info = await SlackAPIService.get_file_info(
                access_token=access_token,
                file_id=event.file_id
            )
            
            if not file_info:
                return
            
            file_data = file_info.get("file", {})
            
            # Get channel if file was shared in a channel
            if file_data.get("shares"):
                shares = file_data["shares"]
                if shares.get("public"):
                    for channel_id in shares["public"].keys():
                        channel = db.execute(
                            select(SlackChannel).where(
                                and_(
                                    SlackChannel.workspace_id == workspace.id,
                                    SlackChannel.channel_id == channel_id
                                )
                            )
                        ).scalar_one_or_none()
                        
                        if channel:
                            await SlackEventsService._process_file(
                                db=db,
                                workspace=workspace,
                                channel=channel,
                                file_data=file_data,
                                access_token=access_token
                            )
            
        except Exception as e:
            print(f"Error handling file event: {e}")
    
    @staticmethod
    async def _process_file(
        db: Session,
        workspace: SlackWorkspace,
        channel: SlackChannel,
        file_data: Dict[str, Any],
        access_token: str
    ):
        """Process and store file attachment"""
        try:
            # Check if attachment already exists
            existing_attachment = db.execute(
                select(SlackAttachment).where(
                    and_(
                        SlackAttachment.workspace_id == workspace.id,
                        SlackAttachment.file_id == file_data.get("id")
                    )
                )
            ).scalar_one_or_none()
            
            if existing_attachment:
                return
            
            # Download file content
            file_content = await SlackAPIService.download_file(
                access_token=access_token,
                file_url=file_data.get("url_private")
            )
            
            if not file_content:
                return
            
            # Create attachment record
            attachment = SlackAttachment(
                org_id=workspace.org_id,
                workspace_id=workspace.id,
                channel_id=channel.id,
                message_id=None,  # File shared directly to channel
                attachment_id=file_data.get("id"),
                file_id=file_data.get("id"),
                filename=file_data.get("name"),
                file_type=file_data.get("filetype"),
                file_size=file_data.get("size"),
                file_url=file_data.get("url_private"),
                permalink=file_data.get("permalink"),
                thumb_url=file_data.get("thumb_360"),
                title=file_data.get("title"),
                description=file_data.get("pretty_type"),
                is_external=file_data.get("is_external", False),
                external_url=file_data.get("external_type"),
                is_public=file_data.get("public_url_shared", False),
                mimetype=file_data.get("mimetype"),
                pretty_type=file_data.get("pretty_type"),
                synced_at=datetime.utcnow()
            )
            
            db.add(attachment)
            db.commit()
            
            # Deferred to v1.0.1 — wire to ingest.tasks.upload_file
            # (file is downloaded above; ingest call is the missing link).
            
        except Exception as e:
            print(f"Error processing file: {e}")
    
    @staticmethod
    async def _handle_app_mention_event(
        db: Session,
        workspace: SlackWorkspace,
        event: SlackAppMentionEvent
    ):
        """Handle app mention event"""
        try:
            # For now, just log the mention
            # In the future, this could trigger AI agent responses
            emit_audit_log(
                db=db,
                org_id=workspace.org_id,
                action="slack.app_mentioned",
                resource_type="slack_message",
                resource_id=event.ts,
                details={
                    "user": event.user,
                    "channel": event.channel,
                    "text": event.text,
                    "thread_ts": event.thread_ts
                },
                performed_by=workspace.org_id
            )
            
            # Deferred to v1.0.1 — AI agent triggers land alongside agents wiring.
            
        except Exception as e:
            print(f"Error handling app mention event: {e}")
    
    @staticmethod
    async def handle_push_event(
        db: Session,
        event_data: Dict[str, Any]
    ) -> bool:
        """Handle pushed events (for testing or manual trigger)"""
        try:
            # Convert to event object
            event_type = event_data.get("type")
            
            if event_type == "message":
                event = SlackMessageEvent(**event_data)
            elif event_type == "file_created":
                event = SlackFileEvent(**event_data)
            elif event_type == "app_mention":
                event = SlackAppMentionEvent(**event_data)
            else:
                event = SlackEvent(**event_data)
            
            # Create callback request structure
            callback_request = SlackEventCallbackRequest(
                token=SLACK_VERIFICATION_TOKEN,
                team_id=event.team_id,
                api_app_id="test",
                event=event,
                type="event_callback",
                event_id="test_event_id",
                event_time=int(datetime.utcnow().timestamp())
            )
            
            # Process event
            return await SlackEventsService.handle_event_callback(
                db=db,
                request=callback_request
            )
            
        except Exception as e:
            print(f"Error handling pushed event: {e}")
            return False
    
    @staticmethod
    def get_event_stats(
        db: Session,
        org_id: UUID,
        workspace_id: Optional[UUID] = None,
        hours: int = 24
    ) -> Dict[str, Any]:
        """Get event statistics for monitoring"""
        from datetime import timedelta
        
        start_time = datetime.utcnow() - timedelta(hours=hours)
        
        # Get message count for recent period
        message_query = select(func.count(SlackMessage.id)).where(
            and_(
                SlackMessage.org_id == org_id,
                SlackMessage.created_at >= start_time
            )
        )
        
        if workspace_id:
            message_query = message_query.where(SlackMessage.workspace_id == workspace_id)
        
        message_count = db.execute(message_query).scalar()
        
        # Get attachment count for recent period
        attachment_query = select(func.count(SlackAttachment.id)).where(
            and_(
                SlackAttachment.org_id == org_id,
                SlackAttachment.created_at_local >= start_time
            )
        )
        
        if workspace_id:
            attachment_query = attachment_query.where(SlackAttachment.workspace_id == workspace_id)
        
        attachment_count = db.execute(attachment_query).scalar()
        
        return {
            "period_hours": hours,
            "message_count": message_count,
            "attachment_count": attachment_count,
            "start_time": start_time,
            "end_time": datetime.utcnow()
        }