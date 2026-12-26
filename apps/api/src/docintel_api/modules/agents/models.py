"""Agent database models.

Per Sprint 13 requirements for Enterprise AI Agent Framework.
Models for agent tasks, execution plans, tool executions, memory, policies, and metrics.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional, Any
from enum import Enum

from sqlalchemy import (
    Column,
    String,
    Text,
    DateTime,
    Integer,
    Boolean,
    ForeignKey,
    Index,
    JSON,
    CheckConstraint,
    UniqueConstraint,
    Numeric as DECIMAL,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship, Mapped, mapped_column
from sqlalchemy.sql import func

from docintel_api.kernel.db.base import Base


class TaskStatus(str, Enum):
    """Agent task status."""
    PENDING = "pending"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StepStatus(str, Enum):
    """Plan step execution status."""
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class ApprovalStatus(str, Enum):
    """Approval request status."""
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class AgentTask(Base):
    """Represents an agent task with multi-step execution."""
    
    __tablename__ = "agent_tasks"
    
    id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    goal: Mapped[str] = mapped_column(Text, nullable=False)  # Primary goal
    status: Mapped[str] = mapped_column(
        String(20), default=TaskStatus.PENDING, nullable=False
    )
    
    # Execution metadata
    execution_plan_id: Mapped[Optional[UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("execution_plans.id"), nullable=True
    )
    current_step_index: Mapped[int] = mapped_column(Integer, default=0)
    steps_total: Mapped[int] = mapped_column(Integer, default=0)
    steps_completed: Mapped[int] = mapped_column(Integer, default=0)
    
    # Timing
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    
    # Results
    result: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    
    # Metrics
    total_cost: Mapped[Decimal] = mapped_column(
        DECIMAL(10, 2), default=Decimal("0.00"), nullable=False
    )
    total_duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    
    # Additional metadata
    extra_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)
    
    # Relationships
    execution_plan = relationship("ExecutionPlan", back_populates="tasks")
    executions = relationship("ToolExecution", back_populates="task")
    approvals = relationship("ApprovalRequest", back_populates="task")
    memory_entries = relationship("AgentMemory", back_populates="task")
    
    # Indexes
    __table_args__ = (
        Index("idx_agent_tasks_org_id", "org_id"),
        Index("idx_agent_tasks_user_id", "user_id"),
        Index("idx_agent_tasks_status", "status"),
        Index("idx_agent_tasks_created_at", "created_at"),
        CheckConstraint("total_cost >= 0", name="check_agent_tasks_total_cost_non_negative"),
        CheckConstraint("total_duration_ms >= 0", name="check_agent_tasks_total_duration_non_negative"),
        CheckConstraint("current_step_index >= 0", name="check_agent_tasks_current_step_index_non_negative"),
        CheckConstraint("steps_total >= 0", name="check_agent_tasks_steps_total_non_negative"),
        CheckConstraint("steps_completed >= 0", name="check_agent_tasks_steps_completed_non_negative"),
        CheckConstraint("steps_completed <= steps_total", name="check_agent_tasks_steps_completed_le_total"),
    )


class ExecutionPlan(Base):
    """Represents a multi-step execution plan."""
    
    __tablename__ = "execution_plans"
    
    id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    
    # Plan details
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    
    # Plan metadata
    total_steps: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost: Mapped[Decimal] = mapped_column(
        DECIMAL(10, 2), default=Decimal("0.00"), nullable=False
    )
    required_approvals: Mapped[int] = mapped_column(Integer, default=0)
    
    # Determinism & audit
    plan_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    llm_model: Mapped[str] = mapped_column(String(100), nullable=False)
    llm_tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    
    # Timing
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    
    # Additional metadata
    extra_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)
    
    # Relationships
    tasks = relationship("AgentTask", back_populates="execution_plan")
    steps = relationship("PlanStep", back_populates="execution_plan")
    
    # Indexes
    __table_args__ = (
        Index("idx_execution_plans_org_id", "org_id"),
        Index("idx_execution_plans_plan_hash", "plan_hash"),
        Index("idx_execution_plans_created_at", "created_at"),
        CheckConstraint("total_steps >= 0", name="check_execution_plans_total_steps_non_negative"),
        CheckConstraint("estimated_duration_ms >= 0", name="check_execution_plans_estimated_duration_non_negative"),
        CheckConstraint("estimated_cost >= 0", name="check_execution_plans_estimated_cost_non_negative"),
    )


class PlanStep(Base):
    """Represents a single step in an execution plan."""
    
    __tablename__ = "plan_steps"
    
    id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    execution_plan_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("execution_plans.id"), nullable=False
    )
    
    # Step details
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default=StepStatus.PENDING, nullable=False
    )
    
    # Action specification
    action_type: Mapped[str] = mapped_column(String(50), nullable=False)  # tool_call,思考, output
    tool_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    tool_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    operation: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    
    # Step description
    description: Mapped[str] = mapped_column(Text, nullable=False)
    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    
    # Tool input/output
    input_data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    output_data: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    
    # Dependencies
    depends_on_steps: Mapped[list[int]] = mapped_column(JSONB, default=list)
    
    # Timing
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    
    # Metrics
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[Decimal] = mapped_column(
        DECIMAL(10, 2), default=Decimal("0.00"), nullable=False
    )
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    
    # Error handling
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    retry_strategy: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    
    # Additional metadata
    extra_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)
    
    # Relationships
    execution_plan = relationship("ExecutionPlan", back_populates="steps")
    
    # Indexes
    __table_args__ = (
        Index("idx_plan_steps_execution_plan_id", "execution_plan_id"),
        Index("idx_plan_steps_step_index", "step_index"),
        Index("idx_plan_steps_status", "status"),
        UniqueConstraint("execution_plan_id", "step_index", name="uq_plan_steps_plan_index"),
        CheckConstraint("duration_ms >= 0", name="check_plan_steps_duration_non_negative"),
        CheckConstraint("cost >= 0", name="check_plan_steps_cost_non_negative"),
        CheckConstraint("retry_count >= 0", name="check_plan_steps_retry_count_non_negative"),
    )


class ToolExecution(Base):
    """Represents a tool execution with detailed tracking."""
    
    __tablename__ = "agent_tool_executions"
    
    id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    task_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_tasks.id"), nullable=False
    )
    step_id: Mapped[Optional[UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("plan_steps.id"), nullable=True
    )
    
    # Tool details
    tool_id: Mapped[str] = mapped_column(String(255), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(255), nullable=False)
    tool_category: Mapped[str] = mapped_column(String(100), nullable=False)
    operation: Mapped[str] = mapped_column(String(255), nullable=False)
    
    # Execution details
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    
    # Input/output
    input_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    output_data: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    
    # Timing
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    
    # Metrics
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[Decimal] = mapped_column(
        DECIMAL(10, 2), default=Decimal("0.00"), nullable=False
    )
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    
    # Error handling
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=300)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    
    # Approval
    approval_id: Mapped[Optional[UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("approval_requests.id"), nullable=True
    )
    
    # Additional metadata
    extra_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)
    
    # Relationships
    task = relationship("AgentTask", back_populates="executions")
    
    # Indexes
    __table_args__ = (
        Index("idx_agent_tool_executions_task_id", "task_id"),
        Index("idx_agent_tool_executions_tool_id", "tool_id"),
        Index("idx_agent_tool_executions_status", "status"),
        Index("idx_agent_tool_executions_created_at", "created_at"),
        Index("idx_agent_tool_executions_approval_id", "approval_id"),
        CheckConstraint("duration_ms >= 0", name="check_agent_tool_executions_duration_non_negative"),
        CheckConstraint("cost >= 0", name="check_agent_tool_executions_cost_non_negative"),
        CheckConstraint("timeout_seconds > 0", name="check_agent_tool_executions_timeout_positive"),
        CheckConstraint("retry_count >= 0", name="check_agent_tool_executions_retry_count_non_negative"),
    )


class ApprovalRequest(Base):
    """Represents a human approval request."""
    
    __tablename__ = "approval_requests"
    
    id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    task_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_tasks.id"), nullable=False
    )
    org_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    requested_by_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    
    # Approval details
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default=ApprovalStatus.PENDING, nullable=False
    )
    
    # Action requiring approval
    action_type: Mapped[str] = mapped_column(String(50), nullable=False)  # tool_call, plan_execution
    tool_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    tool_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    operation: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    
    # Action details
    input_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(20), nullable=False)  # low, medium, high, critical
    
    # Approval policy
    policy_id: Mapped[Optional[UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_policies.id"), nullable=True
    )
    required_approvers: Mapped[int] = mapped_column(Integer, default=1)
    received_approvals: Mapped[int] = mapped_column(Integer, default=0)
    
    # Timing
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decided_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    
    # Decision
    decision: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # approve, reject
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    decided_by_id: Mapped[Optional[UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    
    # Additional metadata
    extra_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)
    
    # Relationships
    task = relationship("AgentTask", back_populates="approvals")
    
    # Indexes
    __table_args__ = (
        Index("idx_approval_requests_task_id", "task_id"),
        Index("idx_approval_requests_org_id", "org_id"),
        Index("idx_approval_requests_requested_by_id", "requested_by_id"),
        Index("idx_approval_requests_status", "status"),
        Index("idx_approval_requests_created_at", "created_at"),
        Index("idx_approval_requests_expires_at", "expires_at"),
        Index("idx_approval_requests_risk_level", "risk_level"),
        CheckConstraint("required_approvers >= 1", name="check_approval_requests_required_approvers_positive"),
        CheckConstraint("received_approvals >= 0", name="check_approval_requests_received_approvals_non_negative"),
        CheckConstraint("received_approvals <= required_approvers", name="check_approval_requests_received_le_required"),
    )


class AgentMemory(Base):
    """Represents session-scoped agent memory."""
    
    __tablename__ = "agent_memory"
    
    id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    task_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_tasks.id"), nullable=False
    )
    org_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    
    # Memory details
    memory_type: Mapped[str] = mapped_column(String(50), nullable=False)  # conversation, task, tool_output, reasoning
    content: Mapped[str] = mapped_column(Text, nullable=False)
    key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    
    # Memory metadata
    extra_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)
    importance: Mapped[float] = mapped_column(Integer, default=0.5)  # 0.0 to 1.0
    
    # Timing
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    accessed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    
    # Cleanup
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    
    # Relationships
    task = relationship("AgentTask", back_populates="memory_entries")
    
    # Indexes
    __table_args__ = (
        Index("idx_agent_memory_task_id", "task_id"),
        Index("idx_agent_memory_org_id", "org_id"),
        Index("idx_agent_memory_type", "memory_type"),
        Index("idx_agent_memory_key", "key"),
        Index("idx_agent_memory_created_at", "created_at"),
        Index("idx_agent_memory_importance", "importance"),
        UniqueConstraint("task_id", "key", name="uq_agent_memory_task_key"),
        CheckConstraint("importance >= 0.0", name="check_agent_memory_importance_min"),
        CheckConstraint("importance <= 1.0", name="check_agent_memory_importance_max"),
    )


class AgentPolicy(Base):
    """Represents agent policies for security, approvals, and limits."""
    
    __tablename__ = "agent_policies"
    
    id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    
    # Policy details
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    policy_type: Mapped[str] = mapped_column(String(50), nullable=False)  # approval, security, rate_limit, safety
    
    # Policy configuration
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    conditions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    actions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    
    # Scope
    applies_to_users: Mapped[list[UUID]] = mapped_column(JSONB, default=list)
    applies_to_roles: Mapped[list[str]] = mapped_column(JSONB, default=list)
    applies_to_tools: Mapped[list[str]] = mapped_column(JSONB, default=list)
    
    # Timing
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    valid_from: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    valid_until: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    
    # Additional metadata
    extra_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)
    
    # Indexes
    __table_args__ = (
        Index("idx_agent_policies_org_id", "org_id"),
        Index("idx_agent_policies_policy_type", "policy_type"),
        Index("idx_agent_policies_enabled", "enabled"),
        Index("idx_agent_policies_priority", "priority"),
        Index("idx_agent_policies_valid_from", "valid_from"),
        Index("idx_agent_policies_valid_until", "valid_until"),
        UniqueConstraint("org_id", "name", name="uq_agent_policies_org_name"),
    )


class AgentMetrics(Base):
    """Represents agent performance and usage metrics."""
    
    __tablename__ = "agent_metrics"
    
    id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False
    )
    user_id: Mapped[Optional[UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    
    # Metric details
    metric_type: Mapped[str] = mapped_column(String(50), nullable=False)  # performance, usage, cost, satisfaction
    metric_name: Mapped[str] = mapped_column(String(255), nullable=False)
    metric_value: Mapped[float] = mapped_column(Integer, nullable=False)
    metric_unit: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    
    # Aggregation
    aggregation_period: Mapped[str] = mapped_column(String(20), nullable=False)  # hour, day, week, month
    period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    period_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    
    # Dimensions
    dimensions: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    
    # Timing
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    
    # Additional metadata
    extra_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)
    
    # Indexes
    __table_args__ = (
        Index("idx_agent_metrics_org_id", "org_id"),
        Index("idx_agent_metrics_user_id", "user_id"),
        Index("idx_agent_metrics_metric_type", "metric_type"),
        Index("idx_agent_metrics_metric_name", "metric_name"),
        Index("idx_agent_metrics_aggregation_period", "aggregation_period"),
        Index("idx_agent_metrics_period_start", "period_start"),
        Index("idx_agent_metrics_recorded_at", "recorded_at"),
        UniqueConstraint(
            "org_id", "metric_type", "metric_name", "aggregation_period", "period_start",
            name="uq_agent_metrics_org_type_name_period"
        ),
    )