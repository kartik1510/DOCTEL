"""Approval Service.

Per Sprint 13 requirements for Human Approval Workflow.
Implements approval requests, decisions, expiration, and audit logging.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Optional, List, Dict

from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.agents.models import (
    ApprovalRequest, AgentTask,
)
from docintel_api.modules.agents.schemas import (
    ApprovalRequestCreate, ApprovalDecision,
)

logger = logging.getLogger(__name__)


class ApprovalService:
    """Service for managing human approval workflows."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize approval service."""
        self.db = db
    
    async def create_approval_request(
        self,
        approval_data: ApprovalRequestCreate,
        org_id: str,
        requested_by_id: str,
    ) -> ApprovalRequest:
        """Create a new approval request."""
        logger.info(f"Creating approval request: {approval_data.title}")
        
        # Verify task belongs to org
        task = await self._get_task(approval_data.task_id, org_id)
        if not task:
            raise ValueError(f"Task {approval_data.task_id} not found")
        
        # Calculate expiration
        expires_at = None
        if approval_data.expires_in_hours:
            expires_at = datetime.utcnow() + timedelta(hours=approval_data.expires_in_hours)
        
        # Create approval request
        approval = ApprovalRequest(
            task_id=approval_data.task_id,
            org_id=org_id,
            requested_by_id=requested_by_id,
            title=approval_data.title,
            description=approval_data.description,
            status=ApprovalStatus.PENDING,
            action_type=approval_data.action_type,
            tool_id=approval_data.tool_id,
            tool_name=approval_data.tool_name,
            operation=approval_data.operation,
            input_data=approval_data.input_data,
            risk_level=approval_data.risk_level,
            required_approvers=approval_data.required_approvers,
            received_approvals=0,
            expires_at=expires_at,
            policy_id=approval_data.policy_id,
            extra_metadata=approval_data.metadata or {},
        )
        
        self.db.add(approval)
        await self.db.commit()
        await self.db.refresh(approval)
        
        logger.info(f"Created approval request {approval.id}")
        return approval
    
    async def get_approval(
        self,
        approval_id: str,
        org_id: str,
    ) -> Optional[ApprovalRequest]:
        """Get approval request by ID."""
        result = await self.db.execute(
            select(ApprovalRequest).where(
                and_(
                    ApprovalRequest.id == approval_id,
                    ApprovalRequest.org_id == org_id,
                )
            )
        )
        return result.scalar_one_or_none()
    
    async def make_approval_decision(
        self,
        approval_id: str,
        decision: ApprovalDecision,
        org_id: str,
        decided_by_id: str,
    ) -> Optional[ApprovalRequest]:
        """Make an approval decision.
        
        Args:
            approval_id: Approval request ID
            decision: Decision data (approve/reject + reason)
            org_id: Organization ID
            decided_by_id: User making the decision
            
        Returns:
            Updated approval request
        """
        logger.info(f"Making decision on approval {approval_id}: {decision.decision}")
        
        # Get approval request
        approval = await self.get_approval(approval_id, org_id)
        if not approval:
            raise ValueError(f"Approval request {approval_id} not found")
        
        # Check if approval can be decided
        if approval.status != ApprovalStatus.PENDING:
            raise ValueError(f"Cannot decide approval in status: {approval.status}")
        
        # Check if approval has expired
        if approval.expires_at and approval.expires_at < datetime.utcnow():
            approval.status = ApprovalStatus.EXPIRED
            await self.db.commit()
            raise ValueError("Approval request has expired")
        
        # Update approval based on decision
        if decision.decision == "approve":
            approval.received_approvals += 1
            
            # Check if we have enough approvals
            if approval.received_approvals >= approval.required_approvers:
                approval.status = ApprovalStatus.APPROVED
                approval.decision = "approve"
                approval.decided_by_id = decided_by_id
                approval.decided_at = datetime.utcnow()
        else:  # reject
            approval.status = ApprovalStatus.REJECTED
            approval.decision = "reject"
            approval.decided_by_id = decided_by_id
            approval.decided_at = datetime.utcnow()
        
        approval.reason = decision.reason
        
        await self.db.commit()
        await self.db.refresh(approval)
        
        logger.info(
            f"Approval {approval_id} decided: {approval.status}, "
            f"approvals: {approval.received_approvals}/{approval.required_approvers}"
        )
        
        return approval
    
    async def cancel_approval(
        self,
        approval_id: str,
        org_id: str,
    ) -> Optional[ApprovalRequest]:
        """Cancel an approval request."""
        logger.info(f"Cancelling approval {approval_id}")
        
        approval = await self.get_approval(approval_id, org_id)
        if not approval:
            raise ValueError(f"Approval request {approval_id} not found")
        
        if approval.status != ApprovalStatus.PENDING:
            raise ValueError(f"Cannot cancel approval in status: {approval.status}")
        
        approval.status = ApprovalStatus.CANCELLED
        
        await self.db.commit()
        await self.db.refresh(approval)
        
        logger.info(f"Cancelled approval {approval_id}")
        return approval
    
    async def get_pending_approvals(
        self,
        org_id: str,
        user_id: Optional[str] = None,
        limit: int = 50,
    ) -> List[ApprovalRequest]:
        """Get pending approval requests."""
        filters = [
            ApprovalRequest.org_id == org_id,
            ApprovalRequest.status == ApprovalStatus.PENDING,
        ]
        
        # Filter out expired approvals
        filters.append(
            or_(
                ApprovalRequest.expires_at.is_(None),
                ApprovalRequest.expires_at > datetime.utcnow()
            )
        )
        
        result = await self.db.execute(
            select(ApprovalRequest)
            .where(and_(*filters))
            .order_by(ApprovalRequest.created_at.desc())
            .limit(limit)
        )
        
        return result.scalars().all()
    
    async def get_user_approvals(
        self,
        org_id: str,
        user_id: str,
        status: Optional[ApprovalStatus] = None,
        limit: int = 50,
    ) -> List[ApprovalRequest]:
        """Get approvals for a specific user."""
        filters = [
            ApprovalRequest.org_id == org_id,
            ApprovalRequest.requested_by_id == user_id,
        ]
        
        if status:
            filters.append(ApprovalRequest.status == status)
        
        result = await self.db.execute(
            select(ApprovalRequest)
            .where(and_(*filters))
            .order_by(ApprovalRequest.created_at.desc())
            .limit(limit)
        )
        
        return result.scalars().all()
    
    async def get_task_approvals(
        self,
        task_id: str,
        org_id: str,
    ) -> List[ApprovalRequest]:
        """Get all approvals for a task."""
        result = await self.db.execute(
            select(ApprovalRequest).where(
                and_(
                    ApprovalRequest.task_id == task_id,
                    ApprovalRequest.org_id == org_id,
                )
            )
            .order_by(ApprovalRequest.created_at)
        )
        
        return result.scalars().all()
    
    async def check_expired_approvals(self, org_id: str) -> int:
        """Check and update expired approvals.
        
        Returns:
            Number of expired approvals updated
        """
        result = await self.db.execute(
            select(ApprovalRequest).where(
                and_(
                    ApprovalRequest.org_id == org_id,
                    ApprovalRequest.status == ApprovalStatus.PENDING,
                    ApprovalRequest.expires_at < datetime.utcnow()
                )
            )
        )
        expired_approvals = result.scalars().all()
        
        count = 0
        for approval in expired_approvals:
            approval.status = ApprovalStatus.EXPIRED
            count += 1
        
        await self.db.commit()
        
        logger.info(f"Marked {count} approvals as expired for org {org_id}")
        return count
    
    async def get_approval_statistics(
        self,
        org_id: str,
        days: int = 30,
    ) -> Dict[str, Any]:
        """Get approval statistics for the organization."""
        cutoff_date = datetime.utcnow() - timedelta(days=days)
        
        # Get all approvals in time period
        result = await self.db.execute(
            select(ApprovalRequest).where(
                and_(
                    ApprovalRequest.org_id == org_id,
                    ApprovalRequest.created_at >= cutoff_date
                )
            )
        )
        approvals = result.scalars().all()
        
        # Calculate statistics
        total = len(approvals)
        approved = len([a for a in approvals if a.status == ApprovalStatus.APPROVED])
        rejected = len([a for a in approvals if a.status == ApprovalStatus.REJECTED])
        expired = len([a for a in approvals if a.status == ApprovalStatus.EXPIRED])
        pending = len([a for a in approvals if a.status == ApprovalStatus.PENDING])
        
        # Calculate approval rate
        decided = approved + rejected
        approval_rate = (approved / decided * 100) if decided > 0 else 0
        
        # Statistics by risk level
        by_risk_level = {}
        for approval in approvals:
            risk_level = approval.risk_level
            if risk_level not in by_risk_level:
                by_risk_level[risk_level] = {
                    "total": 0,
                    "approved": 0,
                    "rejected": 0,
                }
            by_risk_level[risk_level]["total"] += 1
            if approval.status == ApprovalStatus.APPROVED:
                by_risk_level[risk_level]["approved"] += 1
            elif approval.status == ApprovalStatus.REJECTED:
                by_risk_level[risk_level]["rejected"] += 1
        
        # Average time to decision
        decided_approvals = [a for a in approvals if a.decided_at]
        avg_decision_time_hours = 0.0
        if decided_approvals:
            total_time = sum(
                (a.decided_at - a.created_at).total_seconds() / 3600
                for a in decided_approvals
            )
            avg_decision_time_hours = total_time / len(decided_approvals)
        
        return {
            "period_days": days,
            "total_requests": total,
            "approved": approved,
            "rejected": rejected,
            "expired": expired,
            "pending": pending,
            "approval_rate_percent": round(approval_rate, 2),
            "by_risk_level": by_risk_level,
            "avg_decision_time_hours": round(avg_decision_time_hours, 2),
        }
    
    async def create_task_approval(
        self,
        task_id: str,
        org_id: str,
        user_id: str,
        title: str,
        description: str,
        action_type: str,
        risk_level: RiskLevelEnum,
        **kwargs,
    ) -> ApprovalRequest:
        """Create an approval request for a task."""
        approval_data = ApprovalRequestCreate(
            task_id=task_id,
            title=title,
            description=description,
            action_type=action_type,
            input_data=kwargs.get("input_data", {}),
            risk_level=risk_level,
            tool_id=kwargs.get("tool_id"),
            tool_name=kwargs.get("tool_name"),
            operation=kwargs.get("operation"),
            required_approvers=kwargs.get("required_approvers", 1),
            expires_in_hours=kwargs.get("expires_in_hours", 24),
            policy_id=kwargs.get("policy_id"),
            metadata=kwargs.get("metadata", {}),
        )
        
        return await self.create_approval_request(approval_data, org_id, user_id)
    
    async def create_tool_approval(
        self,
        task_id: str,
        org_id: str,
        user_id: str,
        tool_id: str,
        tool_name: str,
        operation: str,
        input_data: Dict[str, Any],
        risk_level: RiskLevelEnum,
    ) -> ApprovalRequest:
        """Create an approval request for a tool execution."""
        title = f"Tool Execution: {tool_name}.{operation}"
        description = f"Approval required for {operation} operation on {tool_name}"
        
        approval_data = ApprovalRequestCreate(
            task_id=task_id,
            title=title,
            description=description,
            action_type="tool_call",
            tool_id=tool_id,
            tool_name=tool_name,
            operation=operation,
            input_data=input_data,
            risk_level=risk_level,
            required_approvers=1,
            expires_in_hours=4,  # Tool approvals expire faster
        )
        
        return await self.create_approval_request(approval_data, org_id, user_id)
    
    async def get_approval_audit_trail(
        self,
        task_id: str,
        org_id: str,
    ) -> List[Dict[str, Any]]:
        """Get audit trail for all approvals related to a task."""
        approvals = await self.get_task_approvals(task_id, org_id)
        
        audit_trail = []
        for approval in approvals:
            audit_entry = {
                "approval_id": str(approval.id),
                "task_id": str(approval.task_id),
                "title": approval.title,
                "description": approval.description,
                "status": approval.status,
                "action_type": approval.action_type,
                "tool_name": approval.tool_name,
                "operation": approval.operation,
                "risk_level": approval.risk_level,
                "requested_by_id": str(approval.requested_by_id),
                "created_at": approval.created_at.isoformat(),
                "expires_at": approval.expires_at.isoformat() if approval.expires_at else None,
                "decided_at": approval.decided_at.isoformat() if approval.decided_at else None,
                "decision": approval.decision,
                "reason": approval.reason,
                "decided_by_id": str(approval.decided_by_id) if approval.decided_by_id else None,
                "required_approvers": approval.required_approvers,
                "received_approvals": approval.received_approvals,
            }
            audit_trail.append(audit_entry)
        
        return audit_trail
    
    async def _get_task(
        self,
        task_id: str,
        org_id: str,
    ) -> Optional[AgentTask]:
        """Get task by ID and org."""
        result = await self.db.execute(
            select(AgentTask).where(
                and_(
                    AgentTask.id == task_id,
                    AgentTask.org_id == org_id,
                )
            )
        )
        return result.scalar_one_or_none()
    
    async def batch_approve(
        self,
        approval_ids: List[str],
        org_id: str,
        decided_by_id: str,
        reason: Optional[str] = None,
    ) -> List[ApprovalRequest]:
        """Batch approve multiple approval requests."""
        approved = []
        
        for approval_id in approval_ids:
            try:
                decision = ApprovalDecision(
                    decision="approve",
                    reason=reason or "Batch approved",
                )
                approval = await self.make_approval_decision(
                    approval_id, decision, org_id, decided_by_id
                )
                if approval:
                    approved.append(approval)
            except Exception as e:
                logger.error(f"Failed to approve {approval_id}: {e}")
                continue
        
        logger.info(f"Batch approved {len(approved)}/{len(approval_ids)} requests")
        return approved
    
    async def batch_reject(
        self,
        approval_ids: List[str],
        org_id: str,
        decided_by_id: str,
        reason: Optional[str] = None,
    ) -> List[ApprovalRequest]:
        """Batch reject multiple approval requests."""
        rejected = []
        
        for approval_id in approval_ids:
            try:
                decision = ApprovalDecision(
                    decision="reject",
                    reason=reason or "Batch rejected",
                )
                approval = await self.make_approval_decision(
                    approval_id, decision, org_id, decided_by_id
                )
                if approval:
                    rejected.append(approval)
            except Exception as e:
                logger.error(f"Failed to reject {approval_id}: {e}")
                continue
        
        logger.info(f"Batch rejected {len(rejected)}/{len(approval_ids)} requests")
        return rejected