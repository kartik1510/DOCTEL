"""
Slack User Service - User mapping and management

Service for mapping Slack users to internal identity system and managing user data.
"""

from typing import List, Optional, Dict, Any, Tuple
from uuid import UUID
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import select, func, and_, or_

from docintel_api.modules.slack.models import (
    SlackWorkspace, SlackUser
)
from docintel_api.modules.slack.services import (
    SlackAPIService, SlackOAuthService
)


class SlackUserService:
    """Service for managing Slack users and identity mapping"""
    
    @staticmethod
    async def discover_users(
        db: Session,
        workspace: SlackWorkspace,
        force_refresh: bool = False
    ) -> Tuple[List[SlackUser], int]:
        """Discover users from Slack workspace"""
        # Decrypt access token
        access_token = SlackOAuthService.decrypt_token(workspace.access_token)
        
        # List users from Slack
        users_data = await SlackAPIService.list_users(access_token=access_token)
        
        if not users_data:
            return [], 0
        
        discovered_users = []
        new_users_count = 0
        
        for user_data in users_data:
            # Skip deleted users
            if user_data.get("deleted"):
                continue
            
            # Skip bots (we handle them separately)
            if user_data.get("is_bot"):
                continue
            
            # Get detailed user info to get email
            user_info = await SlackAPIService.get_user_info(
                access_token=access_token,
                user_id=user_data["id"]
            )
            
            if not user_info:
                continue
            
            user_details = user_info.get("user", {})
            
            # Try to map to internal user by email
            internal_user_id = None
            if user_details.get("profile", {}).get("email"):
                internal_user_id = SlackUserService._find_internal_user_by_email(
                    db,
                    workspace.org_id,
                    user_details["profile"]["email"]
                )
            
            # Check if user already exists
            existing_user = db.execute(
                select(SlackUser).where(
                    and_(
                        SlackUser.workspace_id == workspace.id,
                        SlackUser.slack_user_id == user_data["id"]
                    )
                )
            ).scalar_one_or_none()
            
            if existing_user:
                # Update existing user
                existing_user.slack_username = user_data.get("name")
                existing_user.display_name = user_details.get("profile", {}).get("display_name")
                existing_user.real_name = user_details.get("real_name")
                existing_user.email = user_details.get("profile", {}).get("email")
                existing_user.avatar_url = user_details.get("profile", {}).get("image_192")
                existing_user.is_admin = user_details.get("is_admin", False)
                existing_user.is_owner = user_details.get("is_owner", False)
                existing_user.internal_user_id = internal_user_id
                existing_user.updated_at = datetime.utcnow()
                
                discovered_users.append(existing_user)
            else:
                # Create new user
                user = SlackUser(
                    org_id=workspace.org_id,
                    workspace_id=workspace.id,
                    slack_user_id=user_data["id"],
                    slack_username=user_data.get("name"),
                    display_name=user_details.get("profile", {}).get("display_name"),
                    real_name=user_data.get("real_name"),
                    email=user_details.get("profile", {}).get("email"),
                    avatar_url=user_details.get("profile", {}).get("image_192"),
                    is_bot=False,
                    is_admin=user_details.get("is_admin", False),
                    is_owner=user_details.get("is_owner", False),
                    internal_user_id=internal_user_id,
                    created_at=datetime.fromtimestamp(float(user_data.get("created", 0))) if user_data.get("created") else None
                )
                
                db.add(user)
                discovered_users.append(user)
                new_users_count += 1
        
        db.commit()
        
        return discovered_users, new_users_count
    
    @staticmethod
    def _find_internal_user_by_email(db: Session, org_id: UUID, email: str) -> Optional[UUID]:
        """Find internal user by email.

        Deferred to v1.0.1 — full identity.module integration lands in the
        release branch. The scaffolding below shows the intended query
        shape; it returns ``None`` when no matching row exists.
        """
        try:
            from docintel_api.modules.identity.models import User
            
            user = db.execute(
                select(User.id).where(
                    and_(
                        User.org_id == org_id,
                        User.email == email
                    )
                )
            ).scalar_one_or_none()
            
            return user
        except Exception:
            # If identity module is not available, return None
            return None
    
    @staticmethod
    async def sync_user(
        db: Session,
        workspace: SlackWorkspace,
        slack_user_id: str
    ) -> Optional[SlackUser]:
        """Sync a specific user from Slack"""
        # Decrypt access token
        access_token = SlackOAuthService.decrypt_token(workspace.access_token)
        
        # Get user info from Slack
        user_info = await SlackAPIService.get_user_info(
            access_token=access_token,
            user_id=slack_user_id
        )
        
        if not user_info:
            return None
        
        user_data = user_info.get("user", {})
        
        # Try to map to internal user by email
        internal_user_id = None
        if user_data.get("profile", {}).get("email"):
            internal_user_id = SlackUserService._find_internal_user_by_email(
                db,
                workspace.org_id,
                user_data["profile"]["email"]
            )
        
        # Check if user already exists
        existing_user = db.execute(
            select(SlackUser).where(
                and_(
                    SlackUser.workspace_id == workspace.id,
                    SlackUser.slack_user_id == slack_user_id
                )
            )
        ).scalar_one_or_none()
        
        if existing_user:
            # Update existing user
            existing_user.slack_username = user_data.get("name")
            existing_user.display_name = user_data.get("profile", {}).get("display_name")
            existing_user.real_name = user_data.get("real_name")
            existing_user.email = user_data.get("profile", {}).get("email")
            existing_user.avatar_url = user_data.get("profile", {}).get("image_192")
            existing_user.is_bot = user_data.get("is_bot", False)
            existing_user.is_admin = user_data.get("is_admin", False)
            existing_user.is_owner = user_data.get("is_owner", False)
            existing_user.internal_user_id = internal_user_id
            existing_user.updated_at = datetime.utcnow()
            
            db.commit()
            db.refresh(existing_user)
            
            return existing_user
        else:
            # Create new user
            user = SlackUser(
                org_id=workspace.org_id,
                workspace_id=workspace.id,
                slack_user_id=slack_user_id,
                slack_username=user_data.get("name"),
                display_name=user_data.get("profile", {}).get("display_name"),
                real_name=user_data.get("real_name"),
                email=user_data.get("profile", {}).get("email"),
                avatar_url=user_data.get("profile", {}).get("image_192"),
                is_bot=user_data.get("is_bot", False),
                is_admin=user_data.get("is_admin", False),
                is_owner=user_data.get("is_owner", False),
                internal_user_id=internal_user_id,
                created_at=datetime.fromtimestamp(float(user_data.get("created", 0))) if user_data.get("created") else None
            )
            
            db.add(user)
            db.commit()
            db.refresh(user)
            
            return user
    
    @staticmethod
    def list_users(
        db: Session,
        org_id: UUID,
        workspace_id: Optional[UUID] = None,
        is_bot: Optional[bool] = None,
        search_query: Optional[str] = None,
        page: int = 1,
        page_size: int = 50
    ) -> Tuple[List[SlackUser], int]:
        """List users with filters"""
        query = select(SlackUser).where(SlackUser.org_id == org_id)
        
        if workspace_id:
            query = query.where(SlackUser.workspace_id == workspace_id)
        
        if is_bot is not None:
            query = query.where(SlackUser.is_bot == is_bot)
        
        if search_query:
            search_pattern = f"%{search_query}%"
            query = query.where(
                or_(
                    SlackUser.slack_username.ilike(search_pattern),
                    SlackUser.display_name.ilike(search_pattern),
                    SlackUser.real_name.ilike(search_pattern),
                    SlackUser.email.ilike(search_pattern)
                )
            )
        
        query = query.order_by(SlackUser.display_name.asc())
        
        # Get total count
        count_query = select(func.count(SlackUser.id)).where(SlackUser.org_id == org_id)
        
        if workspace_id:
            count_query = count_query.where(SlackUser.workspace_id == workspace_id)
        
        if is_bot is not None:
            count_query = count_query.where(SlackUser.is_bot == is_bot)
        
        if search_query:
            search_pattern = f"%{search_query}%"
            count_query = count_query.where(
                or_(
                    SlackUser.slack_username.ilike(search_pattern),
                    SlackUser.display_name.ilike(search_pattern),
                    SlackUser.real_name.ilike(search_pattern),
                    SlackUser.email.ilike(search_pattern)
                )
            )
        
        total = db.execute(count_query).scalar()
        
        # Apply pagination
        offset = (page - 1) * page_size
        users = db.execute(
            query.offset(offset).limit(page_size)
        ).scalars().all()
        
        return users, total
    
    @staticmethod
    def get_user(db: Session, org_id: UUID, user_id: UUID) -> Optional[SlackUser]:
        """Get user by ID"""
        return db.execute(
            select(SlackUser).where(
                and_(
                    SlackUser.id == user_id,
                    SlackUser.org_id == org_id
                )
            )
        ).scalar_one_or_none()
    
    @staticmethod
    def get_user_by_slack_id(
        db: Session,
        org_id: UUID,
        workspace_id: UUID,
        slack_user_id: str
    ) -> Optional[SlackUser]:
        """Get user by Slack user ID"""
        return db.execute(
            select(SlackUser).where(
                and_(
                    SlackUser.workspace_id == workspace_id,
                    SlackUser.slack_user_id == slack_user_id,
                    SlackUser.org_id == org_id
                )
            )
        ).scalar_one_or_none()
    
    @staticmethod
    def update_user_mapping(
        db: Session,
        org_id: UUID,
        user_id: UUID,
        internal_user_id: UUID
    ) -> Optional[SlackUser]:
        """Update internal user mapping"""
        user = SlackUserService.get_user(db, org_id, user_id)
        
        if not user:
            return None
        
        user.internal_user_id = internal_user_id
        user.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(user)
        
        return user
    
    @staticmethod
    def get_user_activity_stats(
        db: Session,
        org_id: UUID,
        user_id: UUID
    ) -> Optional[Dict[str, Any]]:
        """Get activity statistics for a user"""
        user = SlackUserService.get_user(db, org_id, user_id)
        
        if not user:
            return None
        
        from docintel_api.modules.slack.models import SlackMessage, SlackAttachment
        
        # Get message count
        message_count = db.execute(
            select(func.count(SlackMessage.id)).where(
                and_(
                    SlackMessage.user_id == user_id,
                    SlackMessage.org_id == org_id
                )
            )
        ).scalar()
        
        # Get attachment count
        attachment_count = db.execute(
            select(func.count(SlackAttachment.id)).where(
                and_(
                    SlackAttachment.message_id.in_(
                        select(SlackMessage.id).where(SlackMessage.user_id == user_id)
                    ),
                    SlackAttachment.org_id == org_id
                )
            )
        ).scalar()
        
        return {
            "user_id": str(user_id),
            "slack_user_id": user.slack_user_id,
            "slack_username": user.slack_username,
            "display_name": user.display_name,
            "email": user.email,
            "message_count": message_count,
            "attachment_count": attachment_count,
            "is_bot": user.is_bot,
            "is_admin": user.is_admin
        }