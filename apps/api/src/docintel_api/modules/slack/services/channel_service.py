"""
Slack Channel Service - Channel discovery and management

Service for discovering, managing, and synchronizing Slack channels.
"""

from typing import List, Optional, Dict, Any, Tuple
from uuid import UUID
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import select, func, and_, or_

from docintel_api.modules.slack.models import (
    SlackWorkspace, SlackChannel, SlackUser, SlackChannelType
)
from docintel_api.modules.slack.schemas import SlackChannelBase
from docintel_api.modules.slack.services import (
    SlackAPIService, SlackOAuthService
)
from docintel_api.modules.audit.service import emit_audit_log


class SlackChannelService:
    """Service for managing Slack channels"""
    
    @staticmethod
    async def discover_channels(
        db: Session,
        workspace: SlackWorkspace,
        force_refresh: bool = False
    ) -> Tuple[List[SlackChannel], int]:
        """Discover channels from Slack workspace"""
        # Decrypt access token
        access_token = SlackOAuthService.decrypt_token(workspace.access_token)
        
        # List channels from Slack
        channels_data = await SlackAPIService.list_channels(
            access_token=access_token,
            types="public_channel,private_channel",
            exclude_archived=False
        )
        
        if not channels_data:
            return [], 0
        
        discovered_channels = []
        new_channels_count = 0
        
        for channel_data in channels_data:
            # Determine channel type
            if channel_data.get("is_private"):
                channel_type = SlackChannelType.PRIVATE
            elif channel_data.get("is_mpim"):
                channel_type = SlackChannelType.MPDM
            elif channel_data.get("is_im"):
                channel_type = SlackChannelType.DM
            else:
                channel_type = SlackChannelType.PUBLIC
            
            # Check if channel already exists
            existing_channel = db.execute(
                select(SlackChannel).where(
                    and_(
                        SlackChannel.workspace_id == workspace.id,
                        SlackChannel.channel_id == channel_data["id"]
                    )
                )
            ).scalar_one_or_none()
            
            if existing_channel:
                # Update existing channel
                existing_channel.channel_name = channel_data["name"]
                existing_channel.channel_type = channel_type
                existing_channel.topic = channel_data.get("topic", {}).get("value")
                existing_channel.purpose = channel_data.get("purpose", {}).get("value")
                existing_channel.is_archived = channel_data.get("is_archived", False)
                existing_channel.is_shared = channel_data.get("is_shared", False)
                existing_channel.is_private = channel_data.get("is_private", False)
                existing_channel.member_count = channel_data.get("num_members", 0)
                existing_channel.updated_at = datetime.utcnow()
                
                discovered_channels.append(existing_channel)
            else:
                # Create new channel
                channel = SlackChannel(
                    org_id=workspace.org_id,
                    workspace_id=workspace.id,
                    channel_id=channel_data["id"],
                    channel_name=channel_data["name"],
                    channel_type=channel_type,
                    topic=channel_data.get("topic", {}).get("value"),
                    purpose=channel_data.get("purpose", {}).get("value"),
                    is_archived=channel_data.get("is_archived", False),
                    is_shared=channel_data.get("is_shared", False),
                    is_private=channel_data.get("is_private", False),
                    is_selected=False,  # Default to not selected
                    member_count=channel_data.get("num_members", 0),
                    created_at=datetime.fromtimestamp(float(channel_data["created"])) if channel_data.get("created") else None
                )
                
                db.add(channel)
                discovered_channels.append(channel)
                new_channels_count += 1
        
        db.commit()
        
        return discovered_channels, new_channels_count
    
    @staticmethod
    def list_channels(
        db: Session,
        org_id: UUID,
        workspace_id: Optional[UUID] = None,
        channel_type: Optional[SlackChannelType] = None,
        is_selected: Optional[bool] = None,
        is_archived: bool = False,
        page: int = 1,
        page_size: int = 50
    ) -> Tuple[List[SlackChannel], int]:
        """List channels with filters"""
        query = select(SlackChannel).where(
            and_(
                SlackChannel.org_id == org_id,
                SlackChannel.is_archived == is_archived
            )
        )
        
        if workspace_id:
            query = query.where(SlackChannel.workspace_id == workspace_id)
        
        if channel_type:
            query = query.where(SlackChannel.channel_type == channel_type)
        
        if is_selected is not None:
            query = query.where(SlackChannel.is_selected == is_selected)
        
        query = query.order_by(SlackChannel.channel_name.asc())
        
        # Get total count
        count_query = select(func.count(SlackChannel.id)).where(
            and_(
                SlackChannel.org_id == org_id,
                SlackChannel.is_archived == is_archived
            )
        )
        
        if workspace_id:
            count_query = count_query.where(SlackChannel.workspace_id == workspace_id)
        
        if channel_type:
            count_query = count_query.where(SlackChannel.channel_type == channel_type)
        
        if is_selected is not None:
            count_query = count_query.where(SlackChannel.is_selected == is_selected)
        
        total = db.execute(count_query).scalar()
        
        # Apply pagination
        offset = (page - 1) * page_size
        channels = db.execute(
            query.offset(offset).limit(page_size)
        ).scalars().all()
        
        return channels, total
    
    @staticmethod
    def get_channel(db: Session, org_id: UUID, channel_id: UUID) -> Optional[SlackChannel]:
        """Get channel by ID"""
        return db.execute(
            select(SlackChannel).where(
                and_(
                    SlackChannel.id == channel_id,
                    SlackChannel.org_id == org_id
                )
            )
        ).scalar_one_or_none()
    
    @staticmethod
    async def validate_channel_access(
        db: Session,
        workspace: SlackWorkspace,
        channel: SlackChannel
    ) -> Dict[str, Any]:
        """Validate if workspace bot can access channel"""
        # Decrypt access token
        access_token = SlackOAuthService.decrypt_token(workspace.access_token)
        
        # Try to get channel info
        channel_info = await SlackAPIService.get_channel_info(
            access_token=access_token,
            channel_id=channel.channel_id
        )
        
        if not channel_info:
            return {
                "can_access": False,
                "reason": "Cannot access channel - permission denied or channel not found"
            }
        
        # Check if bot is a member
        if not channel_info.get("channel", {}).get("is_member", False):
            # Try to join the channel
            joined = await SlackAPIService.join_channel(
                access_token=access_token,
                channel_id=channel.channel_id
            )
            
            if not joined:
                return {
                    "can_access": False,
                    "reason": "Bot cannot join channel - insufficient permissions"
                }
        
        return {
            "can_access": True,
            "reason": None
        }
    
    @staticmethod
    def select_channels(
        db: Session,
        org_id: UUID,
        channel_ids: List[UUID]
    ) -> int:
        """Select channels for synchronization"""
        # First, deselect all channels for this workspace
        channels_to_deselect = db.execute(
            select(SlackChannel).where(
                and_(
                    SlackChannel.org_id == org_id,
                    SlackChannel.id.in_(channel_ids)  # Get workspace IDs from these channels
                )
            )
        ).scalars().all()
        
        if channels_to_deselect:
            workspace_id = channels_to_deselect[0].workspace_id
            
            # Deselect all channels in the workspace
            db.execute(
                update(SlackChannel)
                .where(
                    and_(
                        SlackChannel.workspace_id == workspace_id,
                        SlackChannel.org_id == org_id
                    )
                )
                .values(is_selected=False)
            )
        
        # Select specified channels
        selected_count = 0
        
        for channel_id in channel_ids:
            channel = SlackChannelService.get_channel(db, org_id, channel_id)
            if channel:
                channel.is_selected = True
                channel.updated_at = datetime.utcnow()
                selected_count += 1
        
        db.commit()
        
        # Emit audit log
        emit_audit_log(
            db=db,
            org_id=org_id,
            action="slack.channels.selected",
            resource_type="slack_channels",
            resource_id="batch",
            details={
                "selected_count": selected_count,
                "channel_ids": [str(cid) for cid in channel_ids]
            },
            performed_by=org_id
        )
        
        return selected_count
    
    @staticmethod
    def deselect_channels(
        db: Session,
        org_id: UUID,
        channel_ids: List[UUID]
    ) -> int:
        """Deselect channels from synchronization"""
        deselected_count = 0
        
        for channel_id in channel_ids:
            channel = SlackChannelService.get_channel(db, org_id, channel_id)
            if channel:
                channel.is_selected = False
                channel.updated_at = datetime.utcnow()
                deselected_count += 1
        
        db.commit()
        
        # Emit audit log
        emit_audit_log(
            db=db,
            org_id=org_id,
            action="slack.channels.deselected",
            resource_type="slack_channels",
            resource_id="batch",
            details={
                "deselected_count": deselected_count,
                "channel_ids": [str(cid) for cid in channel_ids]
            },
            performed_by=org_id
        )
        
        return deselected_count
    
    @staticmethod
    def get_channel_stats(db: Session, org_id: UUID, channel_id: UUID) -> Optional[Dict[str, Any]]:
        """Get statistics for a specific channel"""
        channel = SlackChannelService.get_channel(db, org_id, channel_id)
        
        if not channel:
            return None
        
        from docintel_api.modules.slack.models import SlackMessage, SlackAttachment
        
        # Get message count
        message_count = db.execute(
            select(func.count(SlackMessage.id)).where(
                and_(
                    SlackMessage.channel_id == channel_id,
                    SlackMessage.org_id == org_id
                )
            )
        ).scalar()
        
        # Get attachment count
        attachment_count = db.execute(
            select(func.count(SlackAttachment.id)).where(
                and_(
                    SlackAttachment.channel_id == channel_id,
                    SlackAttachment.org_id == org_id
                )
            )
        ).scalar()
        
        return {
            "channel_id": channel.channel_id,
            "channel_name": channel.channel_name,
            "channel_type": channel.channel_type,
            "member_count": channel.member_count,
            "message_count": message_count,
            "attachment_count": attachment_count,
            "last_message_at": channel.last_message_at,
            "last_sync_at": channel.last_sync_at,
            "is_selected": channel.is_selected
        }