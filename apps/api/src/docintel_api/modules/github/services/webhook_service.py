"""GitHub webhook service.

Per Sprint 8 requirements for GitHub MCP Connector.
Implements GitHub webhook handling for real-time synchronization triggers.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import Request, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from docintel_api.kernel.audit import emit as audit_emit
from docintel_api.kernel.errors import NotFound, ValidationError
from docintel_api.kernel.log import get_logger
from docintel_api.modules.github.models import (
    GitHubRepository,
    GitHubSyncHistory,
    GitHubWebhook,
    GitHubSyncStatus,
)

logger = get_logger(__name__)

WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "")


class GitHubWebhookService:
    """Service for GitHub webhook operations."""
    
    def __init__(self, session: AsyncSession) -> None:
        """Initialize GitHub webhook service.
        
        Args:
            session: Database session
        """
        self.session = session
    
    async def create_webhook(
        self,
        repository_id: uuid.UUID,
        events: list[str] | None = None,
    ) -> GitHubWebhook:
        """Create a webhook configuration for a repository.
        
        Args:
            repository_id: Repository ID
            events: Webhook events to subscribe to
            
        Returns:
            Created webhook configuration
            
        Raises:
            NotFound: If repository not found
            ValidationError: If webhook already exists
        """
        # Get repository with connection
        result = await self.session.execute(
            select(GitHubRepository)
            .options(selectinload(GitHubRepository.connection))
            .where(GitHubRepository.id == repository_id)
        )
        repository = result.scalar_one_or_none()
        
        if not repository:
            raise NotFound(f"GitHub repository {repository_id} not found")
        
        # Check if webhook already exists
        existing = await self.session.execute(
            select(GitHubWebhook).where(
                GitHubWebhook.repository_id == repository_id
            )
        )
        existing_webhook = existing.scalar_one_or_none()
        
        if existing_webhook:
            # Update existing webhook
            if events:
                existing_webhook.events = events
            existing_webhook.is_active = True
            existing_webhook.updated_at = datetime.now(UTC)
            await self.session.flush()
            
            # Emit audit event
            await audit_emit(
                event_type="github.webhook.updated",
                actor_id=str(repository.org_id),
                org_id=str(repository.org_id),
                resource_type="github_webhook",
                resource_id=str(existing_webhook.id),
                details={
                    "repository_full_name": repository.repository_full_name,
                    "events": existing_webhook.events,
                },
            )
            
            logger.info(
                f"Updated existing webhook for repository {repository.repository_full_name}",
                extra={
                    "org_id": str(repository.org_id),
                    "repository_id": str(repository_id),
                    "webhook_id": str(existing_webhook.id)
                }
            )
            
            return existing_webhook
        
        # Set default events
        if events is None:
            events = ["push", "pull_request", "issues", "release"]
        
        # Generate webhook secret
        webhook_secret = self._generate_webhook_secret()
        
        # Generate webhook URL (in production, this would be the actual public URL)
        webhook_url = f"{os.getenv('API_BASE_URL', 'http://localhost:8000')}/github/webhooks/{repository_id}"
        
        # Create webhook
        webhook = GitHubWebhook(
            connection_id=repository.connection_id,
            repository_id=repository_id,
            webhook_url=webhook_url,
            webhook_secret=webhook_secret,
            events=events,
            is_active=True,
        )
        
        self.session.add(webhook)
        await self.session.flush()
        
        # Update repository webhook settings
        repository.webhook_enabled = True
        repository.webhook_secret = webhook_secret
        await self.session.flush()
        
        # Emit audit event
        await audit_emit(
            event_type="github.webhook.created",
            actor_id=str(repository.org_id),
            org_id=str(repository.org_id),
            resource_type="github_webhook",
            resource_id=str(webhook.id),
            details={
                "repository_full_name": repository.repository_full_name,
                "events": events,
            },
        )
        
        logger.info(
            f"Created webhook for repository {repository.repository_full_name}",
            extra={
                "org_id": str(repository.org_id),
                "repository_id": str(repository_id),
                "webhook_id": str(webhook.id),
                "events": events
            }
        )
        
        return webhook
    
    async def get_webhook(self, webhook_id: uuid.UUID) -> GitHubWebhook:
        """Get a webhook by ID.
        
        Args:
            webhook_id: Webhook ID
            
        Returns:
            Webhook configuration
            
        Raises:
            NotFound: If webhook not found
        """
        result = await self.session.execute(
            select(GitHubWebhook).where(GitHubWebhook.id == webhook_id)
        )
        webhook = result.scalar_one_or_none()
        
        if not webhook:
            raise NotFound(f"GitHub webhook {webhook_id} not found")
        
        return webhook
    
    async def update_webhook(
        self,
        webhook_id: uuid.UUID,
        events: list[str] | None = None,
        is_active: bool | None = None,
    ) -> GitHubWebhook:
        """Update webhook configuration.
        
        Args:
            webhook_id: Webhook ID
            events: Webhook events
            is_active: Enable/disable webhook
            
        Returns:
            Updated webhook configuration
            
        Raises:
            NotFound: If webhook not found
        """
        webhook = await self.get_webhook(webhook_id)
        
        if events is not None:
            webhook.events = events
        
        if is_active is not None:
            webhook.is_active = is_active
        
        webhook.updated_at = datetime.now(UTC)
        await self.session.flush()
        
        # Get repository for audit
        repository = await self.session.get(GitHubRepository, webhook.repository_id)
        if repository:
            # Emit audit event
            await audit_emit(
                event_type="github.webhook.updated",
                actor_id=str(repository.org_id),
                org_id=str(repository.org_id),
                resource_type="github_webhook",
                resource_id=str(webhook_id),
                details={
                    "repository_full_name": repository.repository_full_name,
                    "events": webhook.events,
                    "is_active": webhook.is_active,
                },
            )
        
        logger.info(
            f"Updated webhook {webhook_id}",
            extra={
                "webhook_id": str(webhook_id),
                "repository_id": str(webhook.repository_id),
                "events": webhook.events,
                "is_active": webhook.is_active
            }
        )
        
        return webhook
    
    async def delete_webhook(self, webhook_id: uuid.UUID) -> None:
        """Delete a webhook.
        
        Args:
            webhook_id: Webhook ID
            
        Raises:
            NotFound: If webhook not found
        """
        webhook = await self.get_webhook(webhook_id)
        
        # Get repository for audit and update
        repository = await self.session.get(GitHubRepository, webhook.repository_id)
        if repository:
            repository.webhook_enabled = False
            repository.webhook_secret = None
        
        await self.session.delete(webhook)
        await self.session.flush()
        
        # Emit audit event
        if repository:
            await audit_emit(
                event_type="github.webhook.deleted",
                actor_id=str(repository.org_id),
                org_id=str(repository.org_id),
                resource_type="github_webhook",
                resource_id=str(webhook_id),
                details={
                    "repository_full_name": repository.repository_full_name,
                },
            )
        
        logger.info(
            f"Deleted webhook {webhook_id}",
            extra={
                "webhook_id": str(webhook_id),
                "repository_id": str(webhook.repository_id)
            }
        )
    
    async def handle_webhook(
        self,
        repository_id: uuid.UUID,
        request: Request,
    ) -> dict[str, Any]:
        """Handle incoming GitHub webhook.
        
        Args:
            repository_id: Repository ID
            request: FastAPI request
            
        Returns:
            Response dictionary
            
        Raises:
            NotFound: If webhook not found
            ValidationError: If webhook validation fails
        """
        # Get webhook configuration
        result = await self.session.execute(
            select(GitHubWebhook).where(
                GitHubWebhook.repository_id == repository_id,
                GitHubWebhook.is_active == True,
            )
        )
        webhook = result.scalar_one_or_none()
        
        if not webhook:
            raise NotFound(f"No active webhook found for repository {repository_id}")
        
        # Get raw body
        body_bytes = await request.body()
        
        # Verify signature
        signature = request.headers.get("X-Hub-Signature-256")
        if signature:
            is_valid = self._verify_signature(
                body_bytes,
                signature,
                webhook.webhook_secret,
            )
            if not is_valid:
                logger.warning(
                    f"Invalid webhook signature for repository {repository_id}",
                    extra={
                        "repository_id": str(repository_id),
                        "webhook_id": str(webhook.id)
                    }
                )
                raise ValidationError("Invalid webhook signature")
        
        # Parse payload
        try:
            payload = json.loads(body_bytes.decode("utf-8"))
        except json.JSONDecodeError as e:
            logger.error(
                f"Failed to parse webhook payload: {str(e)}",
                extra={
                    "repository_id": str(repository_id),
                    "webhook_id": str(webhook.id)
                }
            )
            raise ValidationError("Invalid webhook payload")
        
        # Get event type
        event_type = request.headers.get("X-GitHub-Event", "unknown")
        delivery_id = request.headers.get("X-GitHub-Delivery", "")
        
        # Update webhook statistics
        webhook.total_deliveries += 1
        webhook.last_delivery_at = datetime.now(UTC)
        
        try:
            # Process event
            await self._process_event(
                webhook,
                event_type,
                payload,
                delivery_id,
            )
            
            webhook.successful_deliveries += 1
            webhook.last_delivery_status = "success"
            
            logger.info(
                f"Successfully processed webhook event {event_type} for repository {repository_id}",
                extra={
                    "repository_id": str(repository_id),
                    "webhook_id": str(webhook.id),
                    "event_type": event_type,
                    "delivery_id": delivery_id
                }
            )
            
        except Exception as e:
            webhook.failed_deliveries += 1
            webhook.last_delivery_status = "failed"
            webhook.last_error = str(e)
            webhook.last_error_at = datetime.now(UTC)
            
            logger.error(
                f"Failed to process webhook event {event_type}: {str(e)}",
                extra={
                    "repository_id": str(repository_id),
                    "webhook_id": str(webhook.id),
                    "event_type": event_type,
                    "delivery_id": delivery_id,
                    "error": str(e)
                }
            )
            
            # Still return success to avoid GitHub retry storms
            # Error is logged for monitoring
        
        await self.session.flush()
        
        return {
            "status": "processed",
            "event_type": event_type,
            "delivery_id": delivery_id,
        }
    
    async def _process_event(
        self,
        webhook: GitHubWebhook,
        event_type: str,
        payload: dict[str, Any],
        delivery_id: str,
    ) -> None:
        """Process a webhook event.
        
        Args:
            webhook: Webhook configuration
            event_type: Event type
            payload: Event payload
            delivery_id: Delivery ID
            
        Raises:
            ValidationError: If event processing fails
        """
        # Get repository
        repository = await self.session.get(GitHubRepository, webhook.repository_id)
        if not repository:
            raise ValidationError(f"Repository {webhook.repository_id} not found")
        
        # Import sync service (lazy import to avoid circular dependency)
        from docintel_api.modules.github.services.sync_service import GitHubSyncService
        sync_service = GitHubSyncService(self.session)
        
        # Process based on event type
        if event_type == "push":
            await self._process_push_event(repository, payload, delivery_id, sync_service)
        
        elif event_type == "pull_request":
            await self._process_pull_request_event(repository, payload, delivery_id, sync_service)
        
        elif event_type == "issues":
            await self._process_issues_event(repository, payload, delivery_id, sync_service)
        
        elif event_type == "release":
            await self._process_release_event(repository, payload, delivery_id, sync_service)
        
        elif event_type == "ping":
            # GitHub ping event - just acknowledge
            logger.info(
                f"Received ping event for repository {repository.repository_full_name}",
                extra={
                    "repository_id": str(repository.id),
                    "webhook_id": str(webhook.id),
                    "delivery_id": delivery_id
                }
            )
        
        else:
            logger.warning(
                f"Unhandled webhook event type: {event_type}",
                extra={
                    "repository_id": str(repository.id),
                    "webhook_id": str(webhook.id),
                    "event_type": event_type,
                    "delivery_id": delivery_id
                }
            )
    
    async def _process_push_event(
        self,
        repository: GitHubRepository,
        payload: dict[str, Any],
        delivery_id: str,
        sync_service: GitHubSyncService,
    ) -> None:
        """Process push event.
        
        Args:
            repository: Repository
            payload: Event payload
            delivery_id: Delivery ID
            sync_service: Sync service
        """
        # Extract branch name
        ref = payload.get("ref", "")
        branch = ref.replace("refs/heads/", "") if ref.startswith("refs/heads/") else ref
        
        # Check if branch is in sync branches
        if branch not in repository.sync_branches and branch != repository.default_branch:
            logger.info(
                f"Push to non-synced branch {branch}, skipping sync",
                extra={
                    "repository_id": str(repository.id),
                    "branch": branch,
                    "sync_branches": repository.sync_branches
                }
            )
            return
        
        # Trigger incremental sync
        await sync_service.trigger_sync(
            repository_id=repository.id,
            sync_type="webhook",
            branch=branch,
            triggered_by="webhook",
            webhook_event_id=delivery_id,
        )
    
    async def _process_pull_request_event(
        self,
        repository: GitHubRepository,
        payload: dict[str, Any],
        delivery_id: str,
        sync_service: GitHubSyncService,
    ) -> None:
        """Process pull request event.
        
        Args:
            repository: Repository
            payload: Event payload
            delivery_id: Delivery ID
            sync_service: Sync service
        """
        action = payload.get("action", "")
        
        # Only sync on opened, synchronized, or reopened PRs
        if action not in ["opened", "synchronize", "reopened"]:
            logger.info(
                f"Pull request action {action} does not require sync",
                extra={
                    "repository_id": str(repository.id),
                    "action": action
                }
            )
            return
        
        # Extract branch name
        pr_data = payload.get("pull_request", {})
        branch = pr_data.get("head", {}).get("ref", "")
        
        # Trigger incremental sync for PR
        await sync_service.trigger_sync(
            repository_id=repository.id,
            sync_type="webhook",
            branch=branch,
            triggered_by="webhook",
            webhook_event_id=delivery_id,
        )
    
    async def _process_issues_event(
        self,
        repository: GitHubRepository,
        payload: dict[str, Any],
        delivery_id: str,
        sync_service: GitHubSyncService,
    ) -> None:
        """Process issues event.
        
        Args:
            repository: Repository
            payload: Event payload
            delivery_id: Delivery ID
            sync_service: Sync service
        """
        action = payload.get("action", "")
        
        # Only sync on opened, edited, or reopened issues
        if action not in ["opened", "edited", "reopened"]:
            logger.info(
                f"Issue action {action} does not require sync",
                extra={
                    "repository_id": str(repository.id),
                    "action": action
                }
            )
            return
        
        # Trigger incremental sync
        await sync_service.trigger_sync(
            repository_id=repository.id,
            sync_type="webhook",
            triggered_by="webhook",
            webhook_event_id=delivery_id,
        )
    
    async def _process_release_event(
        self,
        repository: GitHubRepository,
        payload: dict[str, Any],
        delivery_id: str,
        sync_service: GitHubSyncService,
    ) -> None:
        """Process release event.
        
        Args:
            repository: Repository
            payload: Event payload
            delivery_id: Delivery ID
            sync_service: Sync service
        """
        action = payload.get("action", "")
        
        # Only sync on published releases
        if action != "published":
            logger.info(
                f"Release action {action} does not require sync",
                extra={
                    "repository_id": str(repository.id),
                    "action": action
                }
            )
            return
        
        # Trigger incremental sync
        await sync_service.trigger_sync(
            repository_id=repository.id,
            sync_type="webhook",
            triggered_by="webhook",
            webhook_event_id=delivery_id,
        )
    
    def _generate_webhook_secret(self) -> str:
        """Generate a secure webhook secret.
        
        Returns:
            Webhook secret string
        """
        import secrets
        return secrets.token_hex(32)
    
    def _verify_signature(
        self,
        payload: bytes,
        signature_header: str,
        secret: str,
    ) -> bool:
        """Verify GitHub webhook signature.
        
        Args:
            payload: Raw payload bytes
            signature_header: Signature header value
            secret: Webhook secret
            
        Returns:
            True if signature is valid
        """
        if not signature_header.startswith("sha256="):
            return False
        
        signature = signature_header[7:]  # Remove "sha256=" prefix
        
        # Compute HMAC
        hmac_signature = hmac.new(
            secret.encode("utf-8"),
            payload,
            hashlib.sha256,
        ).hexdigest()
        
        # Constant-time comparison to prevent timing attacks
        return hmac.compare_digest(hmac_signature, signature)