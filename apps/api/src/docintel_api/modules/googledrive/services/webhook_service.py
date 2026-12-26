"""Google Drive webhook service.

Per Sprint 9 requirements for Google Drive MCP Connector.
Implements Google Drive webhook handling and push notifications.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.db.tenant import current_tenant_id
from docintel_api.kernel.errors import NotFound, ValidationError
from docintel_api.kernel.log import get_logger
from docintel_api.modules.googledrive.models import (
    GoogleDrive,
    GoogleDriveConnection,
    GoogleDriveWebhook,
)

logger = get_logger(__name__)


# =============================================================================
# Webhook Service
# =============================================================================


class GoogleDriveWebhookService:
    """Service for Google Drive webhook operations."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize Google Drive webhook service.
        
        Args:
            session: Database session
        """
        self.session = session
    
    async def register_webhook(
        self,
        connection_id: uuid.UUID,
        drive_id: uuid.UUID,
        webhook_url: str,
        events: list[str] | None = None,
    ) -> GoogleDriveWebhook:
        """Register a webhook for Google Drive changes.
        
        Args:
            connection_id: Connection ID
            drive_id: Drive ID
            webhook_url: Webhook URL
            events: Events to monitor
            
        Returns:
            GoogleDriveWebhook object
            
        Raises:
            NotFound: If connection/drive not found
            Conflict: If webhook already exists
            ValidationError: If webhook registration fails
        """
        # Validate events
        if not events:
            events = ["files", "changes"]
        
        valid_events = ["files", "changes"]
        for event in events:
            if event not in valid_events:
                raise ValidationError(f"Invalid event: {event}")
        
        # Check if webhook already exists
        existing_webhook = await self.session.execute(
            select(GoogleDriveWebhook).where(
                GoogleDriveWebhook.drive_id == drive_id,
            )
        )
        if existing_webhook.scalar_one_or_none():
            # Update existing webhook
            return await self._update_existing_webhook(
                drive_id,
                webhook_url,
                events,
            )
        
        # Get drive and connection
        drive = await self._get_drive(drive_id)
        
        # Register webhook with Google
        webhook_info = await self._register_with_google(
            drive,
            webhook_url,
            events,
        )
        
        # Create webhook record
        webhook = GoogleDriveWebhook(
            connection_id=connection_id,
            drive_id=drive_id,
            webhook_id=webhook_info.get("webhook_id"),
            webhook_url=webhook_url,
            webhook_channel_id=webhook_info.get("channel_id"),
            webhook_channel_token=webhook_info.get("channel_token"),
            resource_id=webhook_info.get("resource_id"),
            resource_uri=webhook_info.get("resource_uri"),
            events=events,
            expiration=webhook_info.get("expiration"),
            is_active=True,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        
        self.session.add(webhook)
        await self.session.commit()
        await self.session.refresh(webhook)
        
        # Emit audit event. actor_id is sourced from the active
        # TenantContext (auth middleware).
        await audit_emit(
            "googledrive.webhook.registered",
            actor_type="user",
            resource_type="googledrive_webhook",
            resource_id=webhook.id,
            detail={
                "drive_id": str(drive_id),
                "webhook_url": webhook_url,
                "events": events,
            },
            session=self.session,
        )

        logger.info(f"Registered webhook for drive {drive_id}")

        return webhook
    
    async def process_webhook_notification(
        self,
        headers: dict[str, str],
        body: dict[str, Any],
    ) -> dict[str, Any]:
        """Process a webhook notification from Google Drive.
        
        Args:
            headers: Request headers
            body: Request body
            
        Returns:
            Dictionary containing processing result
            
        Raises:
            ValidationError: If notification is invalid
        """
        # Validate notification
        await self._validate_notification(headers, body)
        
        # Extract notification data
        channel_id = body.get("X-Goog-Channel-ID")
        resource_state = body.get("X-Goog-Resource-State")
        resource_id = body.get("X-Goog-Resource-Id")
        
        logger.info(
            f"Received webhook notification: channel={channel_id}, state={resource_state}, resource={resource_id}"
        )
        
        # Find webhook by channel ID
        webhook = await self._get_webhook_by_channel(channel_id)
        
        if not webhook:
            logger.warning(f"Webhook not found for channel {channel_id}")
            return {"status": "ignored", "reason": "webhook_not_found"}
        
        # Update webhook statistics
        webhook.total_notifications += 1
        webhook.last_notification_at = datetime.now(UTC)
        
        # Process based on resource state
        if resource_state == "sync":
            # Sync notification - initial sync or re-sync
            result = await self._process_sync_notification(webhook, body)
        elif resource_state == "exists":
            # Resource exists notification
            result = await self._process_change_notification(webhook, body)
        elif resource_state == "not_exists":
            # Resource deleted notification
            result = await self._process_delete_notification(webhook, body)
        else:
            logger.warning(f"Unknown resource state: {resource_state}")
            webhook.failed_notifications += 1
            webhook.last_notification_status = "failed"
            webhook.last_error = f"Unknown resource state: {resource_state}"
            webhook.last_error_at = datetime.now(UTC)
            await self.session.commit()
            
            return {"status": "failed", "reason": "unknown_resource_state"}
        
        # Update webhook statistics
        webhook.successful_notifications += 1
        webhook.last_notification_status = "success"
        webhook.last_error = None
        webhook.last_error_at = None
        webhook.updated_at = datetime.now(UTC)
        
        await self.session.commit()
        await self.session.refresh(webhook)
        
        # Emit audit event. Webhook notifications originate from Google,
        # not from a user — record them as system-actor events.
        await audit_emit(
            "googledrive.webhook.processed",
            actor_type="system",
            resource_type="googledrive_webhook",
            resource_id=webhook.id,
            detail={
                "resource_state": resource_state,
                "result": result,
            },
            session=self.session,
        )

        return {"status": "success", "result": result}
    
    async def renew_webhook(
        self,
        webhook_id: uuid.UUID,
        new_webhook_url: str | None = None,
    ) -> GoogleDriveWebhook:
        """Renew an expiring webhook.
        
        Args:
            webhook_id: Webhook ID
            new_webhook_url: New webhook URL (optional)
            
        Returns:
            Updated GoogleDriveWebhook object
            
        Raises:
            NotFound: If webhook not found
            ValidationError: If webhook renewal fails
        """
        webhook = await self._get_webhook(webhook_id)
        
        # Stop old webhook
        if webhook.resource_id and webhook.webhook_channel_id:
            await self._stop_webhook(webhook)
        
        # Register new webhook
        drive = await self._get_drive(webhook.drive_id)
        webhook_url = new_webhook_url or webhook.webhook_url
        
        webhook_info = await self._register_with_google(
            drive,
            webhook_url,
            webhook.events,
        )
        
        # Update webhook record
        webhook.webhook_id = webhook_info.get("webhook_id")
        webhook.webhook_channel_id = webhook_info.get("channel_id")
        webhook.webhook_channel_token = webhook_info.get("channel_token")
        webhook.resource_id = webhook_info.get("resource_id")
        webhook.resource_uri = webhook_info.get("resource_uri")
        webhook.expiration = webhook_info.get("expiration")
        webhook.is_active = True
        webhook.updated_at = datetime.now(UTC)
        
        await self.session.commit()
        await self.session.refresh(webhook)
        
        logger.info(f"Renewed webhook {webhook_id}")
        
        return webhook
    
    async def delete_webhook(self, webhook_id: uuid.UUID) -> None:
        """Delete a webhook.
        
        Args:
            webhook_id: Webhook ID
            
        Raises:
            NotFound: If webhook not found
        """
        webhook = await self._get_webhook(webhook_id)
        
        # Stop webhook on Google side
        if webhook.resource_id and webhook.webhook_channel_id:
            await self._stop_webhook(webhook)
        
        # Delete webhook record
        await self.session.delete(webhook)
        await self.session.commit()
        
        logger.info(f"Deleted webhook {webhook_id}")
    
    async def check_webhook_expiration(self) -> list[uuid.UUID]:
        """Check for expiring webhooks and return their IDs.
        
        Returns:
            List of webhook IDs that need renewal
        """
        # Find webhooks expiring within 24 hours
        from datetime import timedelta
        
        expiration_threshold = datetime.now(UTC) + timedelta(hours=24)
        
        result = await self.session.execute(
            select(GoogleDriveWebhook).where(
                GoogleDriveWebhook.is_active == True,
                GoogleDriveWebhook.expiration <= expiration_threshold,
                GoogleDriveWebhook.expiration > datetime.now(UTC),
            )
        )
        
        expiring_webhooks = list(result.scalars().all())
        
        logger.info(f"Found {len(expiring_webhooks)} expiring webhooks")
        
        return [webhook.id for webhook in expiring_webhooks]
    
    # =========================================================================
    # Private Helper Methods
    # =========================================================================
    
    async def _register_with_google(
        self,
        drive: GoogleDrive,
        webhook_url: str,
        events: list[str],
    ) -> dict[str, Any]:
        """Register webhook with Google Drive API.
        
        Args:
            drive: GoogleDrive object
            webhook_url: Webhook URL
            events: Events to monitor
            
        Returns:
            Dictionary containing webhook information
            
        Raises:
            ValidationError: If registration fails
        """
        try:
            # Import here to avoid circular imports
            from docintel_api.modules.googledrive.services.oauth_service import GoogleDriveOAuthService
            oauth_service = GoogleDriveOAuthService(self.session)
            connection = await oauth_service.get_connection(drive.connection_id)
            access_token = oauth_service.get_access_token(connection)
            
            # Get Google Drive service
            credentials = Credentials(token=access_token)
            drive_service = build("drive", "v3", credentials=credentials)
            
            # Generate channel ID and token
            channel_id = secrets.token_urlsafe(16)
            channel_token = secrets.token_urlsafe(32)
            
            # Register channel
            body = {
                "id": channel_id,
                "type": "web_hook",
                "address": webhook_url,
                "token": channel_token,
                "params": {
                    "ttl": 604800,  # 7 days (maximum)
                },
            }
            
            # Watch for changes
            result = drive_service.changes().watch(body=body).execute()
            
            return {
                "webhook_id": result.get("resourceId"),
                "channel_id": channel_id,
                "channel_token": channel_token,
                "resource_id": result.get("resourceId"),
                "resource_uri": result.get("resourceUri"),
                "expiration": self._parse_expiration(result.get("expiration")),
            }
            
        except Exception as e:
            logger.error(f"Failed to register webhook with Google: {str(e)}")
            raise ValidationError(f"Failed to register webhook: {str(e)}")
    
    async def _stop_webhook(self, webhook: GoogleDriveWebhook) -> None:
        """Stop webhook on Google Drive API.
        
        Args:
            webhook: GoogleDriveWebhook object
        """
        try:
            # Import here to avoid circular imports
            from docintel_api.modules.googledrive.services.oauth_service import GoogleDriveOAuthService
            oauth_service = GoogleDriveOAuthService(self.session)
            connection = await oauth_service.get_connection(webhook.connection_id)
            access_token = oauth_service.get_access_token(connection)
            
            # Get Google Drive service
            credentials = Credentials(token=access_token)
            drive_service = build("drive", "v3", credentials=credentials)
            
            # Stop channel
            body = {
                "id": webhook.webhook_channel_id,
                "resourceId": webhook.resource_id,
            }
            
            drive_service.channels().stop(body=body).execute()
            
            logger.info(f"Stopped webhook {webhook.webhook_channel_id}")
            
        except Exception as e:
            logger.warning(f"Failed to stop webhook {webhook.webhook_channel_id}: {str(e)}")
    
    async def _validate_notification(
        self,
        headers: dict[str, str],
        body: dict[str, Any],
    ) -> None:
        """Validate webhook notification.
        
        Args:
            headers: Request headers
            body: Request body
            
        Raises:
            ValidationError: If notification is invalid
        """
        # Check required headers
        required_headers = [
            "X-Goog-Channel-ID",
            "X-Goog-Message-Number",
            "X-Goog-Resource-State",
            "X-Goog-Resource-ID",
        ]
        
        for header in required_headers:
            if header not in headers and header not in body:
                raise ValidationError(f"Missing required header: {header}")
        
        # Validate resource state
        resource_state = headers.get("X-Goog-Resource-State") or body.get("X-Goog-Resource-State")
        valid_states = ["sync", "exists", "not_exists"]
        
        if resource_state not in valid_states:
            raise ValidationError(f"Invalid resource state: {resource_state}")
    
    async def _get_webhook_by_channel(self, channel_id: str) -> GoogleDriveWebhook | None:
        """Get webhook by channel ID.
        
        Args:
            channel_id: Channel ID
            
        Returns:
            GoogleDriveWebhook object or None
        """
        result = await self.session.execute(
            select(GoogleDriveWebhook).where(
                GoogleDriveWebhook.webhook_channel_id == channel_id,
            )
        )
        return result.scalar_one_or_none()
    
    async def _process_sync_notification(
        self,
        webhook: GoogleDriveWebhook,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        """Process sync notification.
        
        Args:
            webhook: GoogleDriveWebhook object
            body: Notification body
            
        Returns:
            Processing result
        """
        # Deferred to v1.0.1 — wiring completes the Celery dispatch path.
        raise NotImplementedError(
            "Initial sync from webhook is scheduled for v1.0.1."
        )
    
    async def _process_change_notification(
        self,
        webhook: GoogleDriveWebhook,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        """Process change notification.
        
        Args:
            webhook: GoogleDriveWebhook object
            body: Notification body
            
        Returns:
            Processing result
        """
        logger.info(f"Processing change notification for webhook {webhook.id}")

        # Deferred to v1.0.1 — incremental sync dispatch.
        raise NotImplementedError(
            "Incremental sync trigger from webhook is scheduled for v1.0.1."
        )
    
    async def _process_delete_notification(
        self,
        webhook: GoogleDriveWebhook,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        """Process delete notification.
        
        Args:
            webhook: GoogleDriveWebhook object
            body: Notification body
            
        Returns:
            Processing result
        """
        logger.info(f"Processing delete notification for webhook {webhook.id}")

        # Deferred to v1.0.1 — resource deletion handling.
        raise NotImplementedError(
            "Resource deletion handling is scheduled for v1.0.1."
        )
    
    async def _update_existing_webhook(
        self,
        drive_id: uuid.UUID,
        webhook_url: str,
        events: list[str],
    ) -> GoogleDriveWebhook:
        """Update existing webhook.
        
        Args:
            drive_id: Drive ID
            webhook_url: Webhook URL
            events: Events to monitor
            
        Returns:
            Updated GoogleDriveWebhook object
        """
        existing_webhook = await self.session.execute(
            select(GoogleDriveWebhook).where(
                GoogleDriveWebhook.drive_id == drive_id,
            )
        )
        webhook = existing_webhook.scalar_one_or_none()
        
        if not webhook:
            raise NotFound(f"Webhook not found for drive {drive_id}")
        
        # Update webhook URL and events
        webhook.webhook_url = webhook_url
        webhook.events = events
        webhook.updated_at = datetime.now(UTC)
        
        await self.session.commit()
        await self.session.refresh(webhook)
        
        return webhook
    
    async def _get_drive(self, drive_id: uuid.UUID) -> GoogleDrive:
        """Get drive by ID with error handling.
        
        Args:
            drive_id: Drive ID
            
        Returns:
            GoogleDrive object
            
        Raises:
            NotFound: If drive not found
        """
        result = await self.session.execute(
            select(GoogleDrive).where(
                GoogleDrive.id == drive_id,
                GoogleDrive.org_id == current_tenant_id(),
            ),
        )
        drive = result.scalar_one_or_none()
        
        if not drive:
            raise NotFound(f"Google Drive {drive_id} not found")
        
        return drive
    
    async def _get_webhook(self, webhook_id: uuid.UUID) -> GoogleDriveWebhook:
        """Get webhook by ID with error handling.
        
        Args:
            webhook_id: Webhook ID
            
        Returns:
            GoogleDriveWebhook object
            
        Raises:
            NotFound: If webhook not found
        """
        result = await self.session.execute(
            select(GoogleDriveWebhook).where(GoogleDriveWebhook.id == webhook_id),
        )
        webhook = result.scalar_one_or_none()
        
        if not webhook:
            raise NotFound(f"Webhook {webhook_id} not found")
        
        return webhook
    
    def _parse_expiration(self, expiration_string: str | None) -> datetime | None:
        """Parse expiration string from Google API.
        
        Args:
            expiration_string: Expiration string from Google
            
        Returns:
            datetime object or None
        """
        if not expiration_string:
            return None
        
        try:
            # Google API returns expiration in milliseconds since Unix epoch
            expiration_ms = int(expiration_string)
            return datetime.fromtimestamp(expiration_ms / 1000, UTC)
        except (ValueError, TypeError):
            return None