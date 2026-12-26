"""
Jira Webhook Service - Webhook handling for real-time updates

Service for handling Jira webhooks for incremental synchronization.
"""

from typing import Optional, List, Dict, Any
from datetime import datetime
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import select

from docintel_api.modules.jira.models import JiraWorkspace
from docintel_api.modules.jira.services.jira_sync_service import JiraSyncService
from docintel_api.modules.audit.service import emit_audit_log


class JiraWebhookService:
    """Service for Jira webhook operations"""
    
    def __init__(self, db: Session):
        self.db = db
    
    async def handle_webhook_event(
        self,
        workspace_id: UUID,
        event_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Handle incoming webhook event from Jira
        
        Args:
            workspace_id: Workspace ID
            event_data: Webhook event data
            
        Returns:
            Event handling result
        """
        workspace = self.db.get(JiraWorkspace, workspace_id)
        if not workspace:
            return {
                "success": False,
                "error": "Workspace not found"
            }
        
        # Get event type
        webhook_id = event_data.get("webhookId")
        timestamp = event_data.get("timestamp", datetime.utcnow().isoformat())
        issue_event = event_data.get("issue", {})
        
        # Determine event type
        event_type = self._determine_event_type(event_data)
        
        # Handle different event types
        if event_type == "issue_created":
            result = await self._handle_issue_created(workspace_id, issue_event)
        elif event_type == "issue_updated":
            result = await self._handle_issue_updated(workspace_id, issue_event)
        elif event_type == "issue_deleted":
            result = await self._handle_issue_deleted(workspace_id, issue_event)
        elif event_type == "comment_created":
            result = await self._handle_comment_created(workspace_id, issue_event)
        elif event_type == "comment_updated":
            result = await self._handle_comment_updated(workspace_id, issue_event)
        elif event_type == "comment_deleted":
            result = await self._handle_comment_deleted(workspace_id, issue_event)
        elif event_type == "attachment_created":
            result = await self._handle_attachment_created(workspace_id, issue_event)
        elif event_type == "attachment_deleted":
            result = await self._handle_attachment_deleted(workspace_id, issue_event)
        else:
            result = {
                "success": True,
                "message": f"Event type {event_type} received but not processed"
            }
        
        # Emit audit log
        await emit_audit_log(
            self.db,
            action=f"jira_webhook_{event_type}",
            resource_type="jira_workspace",
            resource_id=str(workspace_id),
            details={
                "webhook_id": webhook_id,
                "event_type": event_type,
                "issue_key": issue_event.get("key"),
                "timestamp": timestamp
            }
        )
        
        return result
    
    def _determine_event_type(self, event_data: Dict[str, Any]) -> str:
        """Determine webhook event type"""
        issue_event = event_data.get("issue", {})
        changelog = event_data.get("changelog", {})
        comment = event_data.get("comment", {})
        
        # Check for comment events
        if comment:
            if event_data.get("transition") or event_data.get("comment_event") == "comment_created":
                return "comment_created"
            elif event_data.get("comment_event") == "comment_updated":
                return "comment_updated"
            elif event_data.get("comment_event") == "comment_deleted":
                return "comment_deleted"
        
        # Check for attachment events (simplified)
        if changelog and "items" in changelog:
            for item in changelog["items"]:
                if item.get("field") == "attachment":
                    if item.get("added"):
                        return "attachment_created"
                    elif item.get("removed"):
                        return "attachment_deleted"
        
        # Check for issue events
        if not issue_event.get("id"):
            return "issue_created"
        elif changelog:
            return "issue_updated"
        else:
            return "issue_updated"  # Default to updated
    
    async def _handle_issue_created(self, workspace_id: UUID, issue_event: Dict[str, Any]) -> Dict[str, Any]:
        """Handle issue created event"""
        from docintel_api.modules.jira.services.jira_issue_service import JiraIssueService
        
        issue_service = JiraIssueService(self.db, workspace_id)
        
        # Sync the new issue
        await issue_service.sync_issue(issue_event)
        
        self.db.commit()
        
        return {
            "success": True,
            "message": f"Issue {issue_event.get('key')} created and synced",
            "issue_key": issue_event.get("key")
        }
    
    async def _handle_issue_updated(self, workspace_id: UUID, issue_event: Dict[str, Any]) -> Dict[str, Any]:
        """Handle issue updated event"""
        from docintel_api.modules.jira.services.jira_issue_service import JiraIssueService
        
        issue_service = JiraIssueService(self.db, workspace_id)
        
        # Sync the updated issue
        await issue_service.sync_issue(issue_event)
        
        self.db.commit()
        
        return {
            "success": True,
            "message": f"Issue {issue_event.get('key')} updated and synced",
            "issue_key": issue_event.get("key")
        }
    
    async def _handle_issue_deleted(self, workspace_id: UUID, issue_event: Dict[str, Any]) -> Dict[str, Any]:
        """Handle issue deleted event"""
        from docintel_api.modules.jira.models import JiraIssue
        
        issue_key = issue_event.get("key")
        
        # Find and delete issue
        issue = self.db.execute(
            select(JiraIssue).where(
                JiraIssue.workspace_id == workspace_id,
                JiraIssue.issue_key == issue_key
            )
        ).scalar_one_or_none()
        
        if issue:
            self.db.delete(issue)
            self.db.commit()
        
        return {
            "success": True,
            "message": f"Issue {issue_key} deleted from local database",
            "issue_key": issue_key
        }
    
    async def _handle_comment_created(self, workspace_id: UUID, issue_event: Dict[str, Any]) -> Dict[str, Any]:
        """Handle comment created event"""
        from docintel_api.modules.jira.services.jira_issue_service import JiraIssueService
        
        issue_service = JiraIssueService(self.db, workspace_id)
        
        # Sync the issue to include new comment
        await issue_service.sync_issue(issue_event)
        
        self.db.commit()
        
        return {
            "success": True,
            "message": f"Comment synced for issue {issue_event.get('key')}",
            "issue_key": issue_event.get("key")
        }
    
    async def _handle_comment_updated(self, workspace_id: UUID, issue_event: Dict[str, Any]) -> Dict[str, Any]:
        """Handle comment updated event"""
        from docintel_api.modules.jira.services.jira_issue_service import JiraIssueService
        
        issue_service = JiraIssueService(self.db, workspace_id)
        
        # Sync the issue to include updated comment
        await issue_service.sync_issue(issue_event)
        
        self.db.commit()
        
        return {
            "success": True,
            "message": f"Comment updated for issue {issue_event.get('key')}",
            "issue_key": issue_event.get("key")
        }
    
    async def _handle_comment_deleted(self, workspace_id: UUID, issue_event: Dict[str, Any]) -> Dict[str, Any]:
        """Handle comment deleted event"""
        # Would need to sync issue to remove deleted comment
        # For now, just log the event
        return {
            "success": True,
            "message": f"Comment deleted for issue {issue_event.get('key')}",
            "issue_key": issue_event.get("key")
        }
    
    async def _handle_attachment_created(self, workspace_id: UUID, issue_event: Dict[str, Any]) -> Dict[str, Any]:
        """Handle attachment created event"""
        from docintel_api.modules.jira.services.jira_issue_service import JiraIssueService
        
        issue_service = JiraIssueService(self.db, workspace_id)
        
        # Sync the issue to include new attachment
        await issue_service.sync_issue(issue_event)
        
        self.db.commit()
        
        return {
            "success": True,
            "message": f"Attachment synced for issue {issue_event.get('key')}",
            "issue_key": issue_event.get("key")
        }
    
    async def _handle_attachment_deleted(self, workspace_id: UUID, issue_event: Dict[str, Any]) -> Dict[str, Any]:
        """Handle attachment deleted event"""
        # Would need to sync issue to remove deleted attachment
        # For now, just log the event
        return {
            "success": True,
            "message": f"Attachment deleted for issue {issue_event.get('key')}",
            "issue_key": issue_event.get("key")
        }
    
    async def register_webhook(
        self,
        workspace_id: UUID,
        webhook_url: str,
        events: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Register webhook with Jira
        
        Args:
            workspace_id: Workspace ID
            webhook_url: Webhook URL
            events: List of events to subscribe to
            
        Returns:
            Webhook registration result
        """
        from docintel_api.modules.jira.services.jira_api_service import JiraAPIService
        
        if events is None:
            events = [
                "jira:issue_created",
                "jira:issue_updated",
                "jira:issue_deleted",
                "comment_created",
                "comment_updated",
                "comment_deleted",
                "attachment_created",
                "attachment_deleted"
            ]
        
        api_service = JiraAPIService(self.db, workspace_id)
        
        try:
            result = await api_service.register_webhook(webhook_url, events)
            
            # Store webhook registration in workspace metadata
            workspace = self.db.get(JiraWorkspace, workspace_id)
            if workspace:
                webhook_metadata = {
                    "webhook_id": result.get("id"),
                    "webhook_url": webhook_url,
                    "events": events,
                    "registered_at": datetime.utcnow().isoformat()
                }
                
                # Update workspace with webhook info (you'd add a field for this)
                pass
            
            return {
                "success": True,
                "webhook_id": result.get("id"),
                "webhook_url": webhook_url,
                "events": events
            }
            
        finally:
            await api_service.close()
    
    async def unregister_webhook(
        self,
        workspace_id: UUID,
        webhook_id: str
    ) -> Dict[str, Any]:
        """
        Unregister webhook from Jira
        
        Args:
            workspace_id: Workspace ID
            webhook_id: Webhook ID to remove
            
        Returns:
            Webhook unregistration result
        """
        from docintel_api.modules.jira.services.jira_api_service import JiraAPIService
        
        api_service = JiraAPIService(self.db, workspace_id)
        
        try:
            await api_service.unregister_webhook(webhook_id)
            
            return {
                "success": True,
                "message": f"Webhook {webhook_id} unregistered"
            }
            
        finally:
            await api_service.close()


# Convenience functions
async def handle_webhook_event(db: Session, workspace_id: UUID, event_data: Dict[str, Any]) -> Dict[str, Any]:
    """Handle webhook event"""
    service = JiraWebhookService(db)
    return await service.handle_webhook_event(workspace_id, event_data)


async def register_webhook(db: Session, workspace_id: UUID, webhook_url: str, **kwargs) -> Dict[str, Any]:
    """Register webhook"""
    service = JiraWebhookService(db)
    return await service.register_webhook(workspace_id, webhook_url, **kwargs)


async def unregister_webhook(db: Session, workspace_id: UUID, webhook_id: str) -> Dict[str, Any]:
    """Unregister webhook"""
    service = JiraWebhookService(db)
    return await service.unregister_webhook(workspace_id, webhook_id)