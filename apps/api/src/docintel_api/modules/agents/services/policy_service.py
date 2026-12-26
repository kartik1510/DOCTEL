"""Policy Service.

Per Sprint 13 requirements for Policy Enforcement.
Implements security policies, rate limits, tool permissions, and safety rules.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional, List, Dict
from enum import Enum

from sqlalchemy import select, and_, or_, func
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.agents.models import (
    AgentPolicy, AgentTask, ApprovalRequest, ToolExecution,
)
from docintel_api.modules.agents.schemas import PolicyTypeEnum, RiskLevelEnum
from docintel_api.modules.agents.schemas import (
    AgentPolicyCreate, AgentPolicyUpdate, AgentTaskCreate,
)

logger = logging.getLogger(__name__)


class PolicyCheck(str, Enum):
    """Policy check result."""
    ALLOWED = "allowed"
    DENIED = "denied"
    REQUIRES_APPROVAL = "requires_approval"


class PolicyService:
    """Service for enforcing agent policies."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize policy service."""
        self.db = db
    
    async def create_policy(
        self,
        policy_data: AgentPolicyCreate,
        org_id: str,
    ) -> AgentPolicy:
        """Create a new agent policy."""
        logger.info(f"Creating policy: {policy_data.name}")
        
        # Validate policy data
        self._validate_policy_data(policy_data)
        
        # Create policy
        policy = AgentPolicy(
            org_id=org_id,
            name=policy_data.name,
            description=policy_data.description,
            policy_type=policy_data.policy_type,
            enabled=policy_data.enabled,
            priority=policy_data.priority,
            conditions=policy_data.conditions,
            actions=policy_data.actions,
            applies_to_users=policy_data.applies_to_users or [],
            applies_to_roles=policy_data.applies_to_roles or [],
            applies_to_tools=policy_data.applies_to_tools or [],
            valid_from=policy_data.valid_from,
            valid_until=policy_data.valid_until,
            extra_metadata=policy_data.metadata or {},
        )
        
        self.db.add(policy)
        await self.db.commit()
        await self.db.refresh(policy)
        
        logger.info(f"Created policy {policy.id}")
        return policy
    
    def _validate_policy_data(self, policy_data: AgentPolicyCreate) -> None:
        """Validate policy data."""
        # Validate policy type
        if policy_data.policy_type not in [pt.value for pt in PolicyTypeEnum]:
            raise ValueError(f"Invalid policy type: {policy_data.policy_type}")
        
        # Validate conditions
        if not policy_data.conditions:
            raise ValueError("Policy must have conditions")
        
        # Validate actions
        if not policy_data.actions:
            raise ValueError("Policy must have actions")
        
        # Validate time range
        if (policy_data.valid_from and policy_data.valid_until and 
            policy_data.valid_from >= policy_data.valid_until):
            raise ValueError("valid_from must be before valid_until")
    
    async def get_policy(
        self,
        policy_id: str,
        org_id: str,
    ) -> Optional[AgentPolicy]:
        """Get policy by ID."""
        result = await self.db.execute(
            select(AgentPolicy).where(
                and_(
                    AgentPolicy.id == policy_id,
                    AgentPolicy.org_id == org_id,
                )
            )
        )
        return result.scalar_one_or_none()
    
    async def list_policies(
        self,
        org_id: str,
        policy_type: Optional[PolicyTypeEnum] = None,
        enabled: Optional[bool] = None,
    ) -> List[AgentPolicy]:
        """List policies with optional filters."""
        filters = [
            AgentPolicy.org_id == org_id,
            AgentPolicy.enabled.is_(True),  # Only active policies
        ]
        
        if policy_type:
            filters.append(AgentPolicy.policy_type == policy_type)
        
        if enabled is not None:
            filters.append(AgentPolicy.enabled == enabled)
        
        # Only get policies that are currently valid
        now = datetime.utcnow()
        filters.append(
            or_(
                AgentPolicy.valid_from.is_(None),
                AgentPolicy.valid_from <= now
            )
        )
        filters.append(
            or_(
                AgentPolicy.valid_until.is_(None),
                AgentPolicy.valid_until >= now
            )
        )
        
        result = await self.db.execute(
            select(AgentPolicy)
            .where(and_(*filters))
            .order_by(AgentPolicy.priority.desc(), AgentPolicy.created_at.desc())
        )
        
        return result.scalars().all()
    
    async def check_task_creation(
        self,
        org_id: str,
        user_id: str,
        task_data: AgentTaskCreate,
    ) -> Dict[str, Any]:
        """Check if task creation is allowed by policies.
        
        Returns:
            Dict with 'allowed' bool and 'reason' str
        """
        policies = await self.list_policies(org_id, PolicyTypeEnum.APPROVAL)
        
        for policy in policies:
            if await self._policy_matches_user(policy, user_id):
                # Check conditions
                if self._check_conditions(policy.conditions, {
                    "action": "task_creation",
                    "task_goal": task_data.goal,
                }):
                    # Check actions
                    if policy.actions.get("require_approval"):
                        return {
                            "allowed": False,
                            "requires_approval": True,
                            "policy_id": str(policy.id),
                            "reason": "Task creation requires approval by policy",
                        }
                    
                    if policy.actions.get("deny"):
                        return {
                            "allowed": False,
                            "requires_approval": False,
                            "policy_id": str(policy.id),
                            "reason": policy.actions.get("deny_reason", "Denied by policy"),
                        }
        
        return {
            "allowed": True,
            "requires_approval": False,
            "reason": "No blocking policies",
        }
    
    async def check_task_execution(
        self,
        org_id: str,
        user_id: str,
        task: AgentTask,
    ) -> Dict[str, Any]:
        """Check if task execution is allowed by policies."""
        policies = await self.list_policies(org_id, PolicyTypeEnum.SECURITY)
        
        for policy in policies:
            if await self._policy_matches_user(policy, user_id):
                # Check conditions
                if self._check_conditions(policy.conditions, {
                    "action": "task_execution",
                    "task_status": task.status,
                    "task_goal": task.goal,
                    "estimated_cost": str(task.execution_plan.estimated_cost) if task.execution_plan else "0",
                }):
                    # Check actions
                    if policy.actions.get("require_approval"):
                        return {
                            "allowed": False,
                            "requires_approval": True,
                            "policy_id": str(policy.id),
                            "reason": "Task execution requires approval by policy",
                        }
                    
                    if policy.actions.get("deny"):
                        return {
                            "allowed": False,
                            "requires_approval": False,
                            "policy_id": str(policy.id),
                            "reason": policy.actions.get("deny_reason", "Denied by policy"),
                        }
        
        return {
            "allowed": True,
            "requires_approval": False,
            "reason": "No blocking policies",
        }
    
    async def check_task_cancellation(
        self,
        org_id: str,
        user_id: str,
        task: AgentTask,
    ) -> Dict[str, Any]:
        """Check if task cancellation is allowed by policies."""
        # Usually allow cancellation unless explicitly blocked
        policies = await self.list_policies(org_id, PolicyTypeEnum.SECURITY)
        
        for policy in policies:
            if await self._policy_matches_user(policy, user_id):
                if self._check_conditions(policy.conditions, {
                    "action": "task_cancellation",
                    "task_status": task.status,
                }):
                    if policy.actions.get("deny_cancellation"):
                        return {
                            "allowed": False,
                            "reason": policy.actions.get("deny_reason", "Cancellation denied by policy"),
                        }
        
        return {
            "allowed": True,
            "reason": "Cancellation allowed",
        }
    
    async def check_tool_execution(
        self,
        org_id: str,
        user_id: str,
        tool_id: str,
        tool_name: str,
        operation: str,
        input_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Check if tool execution is allowed by policies."""
        policies = await self.list_policies(org_id, PolicyTypeEnum.SECURITY)
        
        for policy in policies:
            # Check if policy applies to this tool
            if policy.applies_to_tools and tool_id not in policy.applies_to_tools:
                continue
            
            if await self._policy_matches_user(policy, user_id):
                # Check conditions
                if self._check_conditions(policy.conditions, {
                    "action": "tool_execution",
                    "tool_id": tool_id,
                    "tool_name": tool_name,
                    "operation": operation,
                }):
                    # Determine risk level
                    risk_level = self._calculate_risk_level(operation, input_data)
                    
                    # Check actions based on risk level
                    if risk_level == RiskLevelEnum.CRITICAL:
                        if policy.actions.get("block_critical"):
                            return {
                                "allowed": False,
                                "requires_approval": True,
                                "risk_level": risk_level.value,
                                "policy_id": str(policy.id),
                                "reason": "Critical operation blocked by policy",
                            }
                    
                    elif risk_level == RiskLevelEnum.HIGH:
                        if policy.actions.get("require_approval_high"):
                            return {
                                "allowed": False,
                                "requires_approval": True,
                                "risk_level": risk_level.value,
                                "policy_id": str(policy.id),
                                "reason": "High-risk operation requires approval",
                            }
                    
                    elif risk_level == RiskLevelEnum.MEDIUM:
                        if policy.actions.get("require_approval_medium"):
                            return {
                                "allowed": False,
                                "requires_approval": True,
                                "risk_level": risk_level.value,
                                "policy_id": str(policy.id),
                                "reason": "Medium-risk operation requires approval",
                            }
                    
                    # Low risk operations are generally allowed
                    if policy.actions.get("deny"):
                        return {
                            "allowed": False,
                            "requires_approval": False,
                            "risk_level": risk_level.value,
                            "policy_id": str(policy.id),
                            "reason": policy.actions.get("deny_reason", "Denied by policy"),
                        }
        
        # Default to allowing low-risk operations
        risk_level = self._calculate_risk_level(operation, input_data)
        return {
            "allowed": risk_level in [RiskLevelEnum.LOW, RiskLevelEnum.MEDIUM],
            "requires_approval": risk_level in [RiskLevelEnum.HIGH, RiskLevelEnum.CRITICAL],
            "risk_level": risk_level.value,
            "reason": "Default policy applied",
        }
    
    def _calculate_risk_level(
        self,
        operation: str,
        input_data: Dict[str, Any],
    ) -> RiskLevelEnum:
        """Calculate risk level for a tool operation."""
        operation_lower = operation.lower()
        
        # Critical operations
        critical_keywords = ['delete', 'drop', 'destroy', 'terminate', 'shutdown']
        if any(keyword in operation_lower for keyword in critical_keywords):
            return RiskLevelEnum.CRITICAL
        
        # High-risk operations
        high_keywords = ['create', 'update', 'modify', 'execute', 'run', 'deploy']
        if any(keyword in operation_lower for keyword in high_keywords):
            return RiskLevelEnum.HIGH
        
        # Medium-risk operations
        medium_keywords = ['write', 'change', 'config', 'admin', 'system']
        if any(keyword in operation_lower for keyword in medium_keywords):
            return RiskLevelEnum.MEDIUM
        
        # Default to low risk
        return RiskLevelEnum.LOW
    
    async def check_rate_limits(
        self,
        org_id: str,
        user_id: str,
        action_type: str,
    ) -> Dict[str, Any]:
        """Check if rate limits are respected."""
        policies = await self.list_policies(org_id, PolicyTypeEnum.RATE_LIMIT)
        
        for policy in policies:
            if await self._policy_matches_user(policy, user_id):
                if self._check_conditions(policy.conditions, {
                    "action": action_type,
                }):
                    # Get rate limit settings
                    limits = policy.actions.get("limits", {})
                    
                    if not limits:
                        continue
                    
                    # Check each limit type
                    for limit_type, limit_value in limits.items():
                        if await self._check_rate_limit(
                            org_id, user_id, action_type, limit_type, limit_value
                        ):
                            return {
                                "allowed": False,
                                "reason": f"Rate limit exceeded for {limit_type}",
                                "limit_type": limit_type,
                                "limit_value": limit_value,
                            }
        
        return {
            "allowed": True,
            "reason": "Rate limits within bounds",
        }
    
    async def _check_rate_limit(
        self,
        org_id: str,
        user_id: str,
        action_type: str,
        limit_type: str,
        limit_value: int,
    ) -> bool:
        """Check if a specific rate limit is exceeded."""
        now = datetime.utcnow()
        
        if limit_type == "per_hour":
            time_window = now - timedelta(hours=1)
        elif limit_type == "per_day":
            time_window = now - timedelta(days=1)
        elif limit_type == "per_week":
            time_window = now - timedelta(weeks=1)
        elif limit_type == "per_month":
            time_window = now - timedelta(days=30)
        else:
            return False  # Unknown limit type
        
        # Count actions in time window
        result = await self.db.execute(
            select(func.count(AgentTask.id)).where(
                and_(
                    AgentTask.org_id == org_id,
                    AgentTask.user_id == user_id,
                    AgentTask.created_at >= time_window,
                )
            )
        )
        count = result.scalar() or 0
        
        return count >= limit_value
    
    async def check_safety_rules(
        self,
        content: str,
        content_type: str = "text",
    ) -> Dict[str, Any]:
        """Check content against safety rules."""
        policies = await self.list_policies(
            None,  # Safety rules apply globally
            PolicyTypeEnum.SAFETY,
        )
        
        for policy in policies:
            if self._check_conditions(policy.conditions, {
                "content_type": content_type,
            }):
                # Check for blocked content
                blocked_patterns = policy.actions.get("blocked_patterns", [])
                
                for pattern in blocked_patterns:
                    if pattern.lower() in content.lower():
                        return {
                            "safe": False,
                            "reason": f"Content contains blocked pattern: {pattern}",
                            "pattern": pattern,
                        }
                
                # Check for PII
                if policy.actions.get("block_pii"):
                    if self._contains_pii(content):
                        return {
                            "safe": False,
                            "reason": "Content contains personally identifiable information",
                        }
        
        return {
            "safe": True,
            "reason": "Content passes safety checks",
        }
    
    def _contains_pii(self, content: str) -> bool:
        """Check if content contains PII."""
        import re
        
        # Email pattern
        if re.search(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', content):
            return True
        
        # Phone pattern
        if re.search(r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b', content):
            return True
        
        # SSN pattern
        if re.search(r'\b\d{3}-\d{2}-\d{4}\b', content):
            return True
        
        # Credit card pattern
        if re.search(r'\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b', content):
            return True
        
        return False
    
    async def _policy_matches_user(
        self,
        policy: AgentPolicy,
        user_id: str,
    ) -> bool:
        """Check if policy applies to a user."""
        # If no user/role restrictions, policy applies to all
        if not policy.applies_to_users and not policy.applies_to_roles:
            return True
        
        # Check if user is explicitly listed
        if policy.applies_to_users and user_id in policy.applies_to_users:
            return True
        
        # Check if user has any of the required roles
        # This would need to be implemented based on the actual user/role system
        # For now, we'll implement a basic check
        # In a real implementation, you'd query the user's roles here
        
        return False
    
    def _check_conditions(
        self,
        conditions: Dict[str, Any],
        context: Dict[str, Any],
    ) -> bool:
        """Check if policy conditions match the context."""
        for key, value in conditions.items():
            if key not in context:
                return False
            
            # Simple equality check
            if isinstance(value, str):
                if value.lower() != str(context[key]).lower():
                    return False
            elif isinstance(value, (int, float)):
                if value != context[key]:
                    return False
            elif isinstance(value, list):
                if context[key] not in value:
                    return False
            elif isinstance(value, dict):
                # Handle complex conditions
                if value.get("equals") and str(context[key]) != str(value["equals"]):
                    return False
                if value.get("contains") and value["contains"] not in str(context[key]):
                    return False
                if value.get("regex"):
                    import re
                    if not re.search(value["regex"], str(context[key])):
                        return False
        
        return True
    
    async def get_approval_requirements(
        self,
        org_id: str,
        user_id: str,
        task: AgentTask,
    ) -> Dict[str, Any]:
        """Get approval requirements for a task."""
        required_approvals = []
        
        # Check task creation policies
        task_creation_check = await self.check_task_creation(org_id, user_id, AgentTaskCreate(
            title=task.title,
            goal=task.goal,
        ))
        
        if task_creation_check.get("requires_approval"):
            required_approvals.append({
                "type": "task_creation",
                "policy_id": task_creation_check.get("policy_id"),
                "reason": task_creation_check.get("reason"),
            })
        
        # Check task execution policies
        task_execution_check = await self.check_task_execution(org_id, user_id, task)
        
        if task_execution_check.get("requires_approval"):
            required_approvals.append({
                "type": "task_execution",
                "policy_id": task_execution_check.get("policy_id"),
                "reason": task_execution_check.get("reason"),
            })
        
        # Check rate limits
        rate_limit_check = await self.check_rate_limits(org_id, user_id, "task_creation")
        
        if not rate_limit_check.get("allowed"):
            required_approvals.append({
                "type": "rate_limit",
                "reason": rate_limit_check.get("reason"),
            })
        
        return {
            "requires_approval": len(required_approvals) > 0,
            "approvals": required_approvals,
        }