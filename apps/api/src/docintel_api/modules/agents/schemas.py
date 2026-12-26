"""Agent API schemas.

Per Sprint 13 requirements for Enterprise AI Agent Framework.
Schemas for agent tasks, execution plans, approvals, memory, and metrics.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional, List, TypeVar, Generic
from enum import Enum

from pydantic import BaseModel, Field, validator

T = TypeVar('T')


class TaskStatusEnum(str, Enum):
    """Agent task status enumeration."""
    PENDING = "pending"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StepStatusEnum(str, Enum):
    """Plan step status enumeration."""
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class ApprovalStatusEnum(str, Enum):
    """Approval request status enumeration."""
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class MemoryTypeEnum(str, Enum):
    """Agent memory type enumeration."""
    CONVERSATION = "conversation"
    TASK = "task"
    TOOL_OUTPUT = "tool_output"
    REASONING = "reasoning"


class RiskLevelEnum(str, Enum):
    """Risk level enumeration for approvals."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class PolicyTypeEnum(str, Enum):
    """Agent policy type enumeration."""
    APPROVAL = "approval"
    SECURITY = "security"
    RATE_LIMIT = "rate_limit"
    SAFETY = "safety"


class MetricTypeEnum(str, Enum):
    """Agent metric type enumeration."""
    PERFORMANCE = "performance"
    USAGE = "usage"
    COST = "cost"
    SATISFACTION = "satisfaction"


class AggregationPeriodEnum(str, Enum):
    """Metric aggregation period enumeration."""
    HOUR = "hour"
    DAY = "day"
    WEEK = "week"
    MONTH = "month"


# Agent Task Schemas
class AgentTaskCreate(BaseModel):
    """Schema for creating an agent task."""
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    goal: str = Field(..., min_length=1)
    metadata: Optional[dict[str, Any]] = None


class AgentTaskUpdate(BaseModel):
    """Schema for updating an agent task."""
    status: Optional[TaskStatusEnum] = None
    result: Optional[str] = None
    error: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None


class AgentTaskResponse(BaseModel):
    """Schema for agent task response."""
    id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID
    title: str
    description: Optional[str]
    goal: str
    status: TaskStatusEnum
    execution_plan_id: Optional[uuid.UUID]
    current_step_index: int
    steps_total: int
    steps_completed: int
    created_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    result: Optional[str]
    error: Optional[str]
    total_cost: Decimal
    total_duration_ms: int
    metadata: dict[str, Any]

    class Config:
        from_attributes = True


# Execution Plan Schemas
class PlanStepCreate(BaseModel):
    """Schema for creating a plan step."""
    step_index: int = Field(..., ge=0)
    action_type: str = Field(..., min_length=1, max_length=50)
    tool_id: Optional[str] = None
    tool_name: Optional[str] = None
    operation: Optional[str] = None
    description: str = Field(..., min_length=1)
    reasoning: str = Field(..., min_length=1)
    input_data: dict[str, Any] = Field(default_factory=dict)
    depends_on_steps: list[int] = Field(default_factory=list)
    estimated_duration_ms: int = Field(default=0, ge=0)
    estimated_cost: Decimal = Field(default=Decimal("0.00"), ge=0)


class PlanStepResponse(BaseModel):
    """Schema for plan step response."""
    id: uuid.UUID
    execution_plan_id: uuid.UUID
    step_index: int
    status: StepStatusEnum
    action_type: str
    tool_id: Optional[str]
    tool_name: Optional[str]
    operation: Optional[str]
    description: str
    reasoning: str
    input_data: dict[str, Any]
    output_data: Optional[dict[str, Any]]
    depends_on_steps: list[int]
    created_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    duration_ms: int
    cost: Decimal
    retry_count: int
    error: Optional[str]
    retry_strategy: Optional[str]
    metadata: dict[str, Any]

    class Config:
        from_attributes = True


class ExecutionPlanCreate(BaseModel):
    """Schema for creating an execution plan."""
    goal: str = Field(..., min_length=1)
    reasoning: str = Field(..., min_length=1)
    steps: List[PlanStepCreate] = Field(..., min_length=1)
    estimated_duration_ms: int = Field(default=0, ge=0)
    estimated_cost: Decimal = Field(default=Decimal("0.00"), ge=0)
    required_approvals: int = Field(default=0, ge=0)
    llm_model: str = Field(..., min_length=1, max_length=100)
    llm_tokens_used: int = Field(default=0, ge=0)
    metadata: Optional[dict[str, Any]] = None


class ExecutionPlanResponse(BaseModel):
    """Schema for execution plan response."""
    id: uuid.UUID
    org_id: uuid.UUID
    goal: str
    reasoning: str
    total_steps: int
    estimated_duration_ms: int
    estimated_cost: Decimal
    required_approvals: int
    plan_hash: str
    llm_model: str
    llm_tokens_used: int
    created_at: datetime
    metadata: dict[str, Any]
    steps: List[PlanStepResponse] = []

    class Config:
        from_attributes = True


# Tool Execution Schemas
class ToolExecutionCreate(BaseModel):
    """Schema for creating a tool execution."""
    task_id: uuid.UUID
    step_id: Optional[uuid.UUID] = None
    tool_id: str = Field(..., min_length=1, max_length=255)
    tool_name: str = Field(..., min_length=1, max_length=255)
    tool_category: str = Field(..., min_length=1, max_length=100)
    operation: str = Field(..., min_length=1, max_length=255)
    input_data: dict[str, Any] = Field(..., min_length=1)
    requires_approval: bool = False
    timeout_seconds: int = Field(default=300, gt=0)
    metadata: Optional[dict[str, Any]] = None


class ToolExecutionUpdate(BaseModel):
    """Schema for updating a tool execution."""
    status: Optional[str] = None
    output_data: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    retry_count: Optional[int] = Field(default=0, ge=0)
    approval_id: Optional[uuid.UUID] = None
    metadata: Optional[dict[str, Any]] = None


class ToolExecutionResponse(BaseModel):
    """Schema for tool execution response."""
    id: uuid.UUID
    task_id: uuid.UUID
    step_id: Optional[uuid.UUID]
    tool_id: str
    tool_name: str
    tool_category: str
    operation: str
    status: str
    requires_approval: bool
    input_data: dict[str, Any]
    output_data: Optional[dict[str, Any]]
    created_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    duration_ms: int
    cost: Decimal
    retry_count: int
    error: Optional[str]
    timeout_seconds: int
    cancelled_at: Optional[datetime]
    approval_id: Optional[uuid.UUID]
    metadata: dict[str, Any]

    class Config:
        from_attributes = True


# Approval Request Schemas
class ApprovalRequestCreate(BaseModel):
    """Schema for creating an approval request."""
    task_id: uuid.UUID
    title: str = Field(..., min_length=1, max_length=255)
    description: str = Field(..., min_length=1)
    action_type: str = Field(..., min_length=1, max_length=50)
    tool_id: Optional[str] = None
    tool_name: Optional[str] = None
    operation: Optional[str] = None
    input_data: dict[str, Any] = Field(..., min_length=1)
    risk_level: RiskLevelEnum = Field(..., min_length=1, max_length=20)
    required_approvers: int = Field(default=1, ge=1)
    expires_in_hours: Optional[int] = Field(default=24, ge=1)
    policy_id: Optional[uuid.UUID] = None
    metadata: Optional[dict[str, Any]] = None


class ApprovalDecision(BaseModel):
    """Schema for making an approval decision."""
    decision: str = Field(..., pattern="^(approve|reject)$")
    reason: Optional[str] = None


class ApprovalRequestResponse(BaseModel):
    """Schema for approval request response."""
    id: uuid.UUID
    task_id: uuid.UUID
    org_id: uuid.UUID
    requested_by_id: uuid.UUID
    title: str
    description: str
    status: ApprovalStatusEnum
    action_type: str
    tool_id: Optional[str]
    tool_name: Optional[str]
    operation: Optional[str]
    input_data: dict[str, Any]
    risk_level: RiskLevelEnum
    policy_id: Optional[uuid.UUID]
    required_approvers: int
    received_approvals: int
    created_at: datetime
    expires_at: Optional[datetime]
    decided_at: Optional[datetime]
    decision: Optional[str]
    reason: Optional[str]
    decided_by_id: Optional[uuid.UUID]
    metadata: dict[str, Any]

    class Config:
        from_attributes = True


# Agent Memory Schemas
class AgentMemoryCreate(BaseModel):
    """Schema for creating agent memory."""
    task_id: uuid.UUID
    memory_type: MemoryTypeEnum = Field(..., min_length=1, max_length=50)
    content: str = Field(..., min_length=1)
    key: Optional[str] = Field(default=None, max_length=255)
    metadata: Optional[dict[str, Any]] = None
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    expires_in_hours: Optional[int] = Field(default=None, ge=1)


class AgentMemoryUpdate(BaseModel):
    """Schema for updating agent memory."""
    content: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None
    importance: Optional[float] = Field(default=0.5, ge=0.0, le=1.0)
    expires_in_hours: Optional[int] = Field(default=None, ge=1)


class AgentMemoryResponse(BaseModel):
    """Schema for agent memory response."""
    id: uuid.UUID
    task_id: uuid.UUID
    org_id: uuid.UUID
    memory_type: MemoryTypeEnum
    content: str
    key: Optional[str]
    metadata: dict[str, Any]
    importance: float
    created_at: datetime
    accessed_at: Optional[datetime]
    expires_at: Optional[datetime]

    class Config:
        from_attributes = True


# Agent Policy Schemas
class AgentPolicyCreate(BaseModel):
    """Schema for creating an agent policy."""
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    policy_type: PolicyTypeEnum = Field(..., min_length=1, max_length=50)
    enabled: bool = True
    priority: int = Field(default=0)
    conditions: dict[str, Any] = Field(..., min_length=1)
    actions: dict[str, Any] = Field(..., min_length=1)
    applies_to_users: Optional[List[uuid.UUID]] = None
    applies_to_roles: Optional[List[str]] = None
    applies_to_tools: Optional[List[str]] = None
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    metadata: Optional[dict[str, Any]] = None


class AgentPolicyUpdate(BaseModel):
    """Schema for updating an agent policy."""
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = None
    policy_type: Optional[PolicyTypeEnum] = None
    enabled: Optional[bool] = None
    priority: Optional[int] = None
    conditions: Optional[dict[str, Any]] = None
    actions: Optional[dict[str, Any]] = None
    applies_to_users: Optional[List[uuid.UUID]] = None
    applies_to_roles: Optional[List[str]] = None
    applies_to_tools: Optional[List[str]] = None
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    metadata: Optional[dict[str, Any]] = None


class AgentPolicyResponse(BaseModel):
    """Schema for agent policy response."""
    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    description: Optional[str]
    policy_type: PolicyTypeEnum
    enabled: bool
    priority: int
    conditions: dict[str, Any]
    actions: dict[str, Any]
    applies_to_users: List[uuid.UUID]
    applies_to_roles: List[str]
    applies_to_tools: List[str]
    created_at: datetime
    updated_at: datetime
    valid_from: Optional[datetime]
    valid_until: Optional[datetime]
    metadata: dict[str, Any]

    class Config:
        from_attributes = True


# Agent Metrics Schemas
class AgentMetricsCreate(BaseModel):
    """Schema for creating agent metrics."""
    metric_type: MetricTypeEnum = Field(..., min_length=1, max_length=50)
    metric_name: str = Field(..., min_length=1, max_length=255)
    metric_value: float = Field(..., ge=0)
    metric_unit: Optional[str] = Field(default=None, max_length=50)
    aggregation_period: AggregationPeriodEnum = Field(..., min_length=1, max_length=20)
    period_start: datetime = Field(...)
    period_end: datetime = Field(...)
    user_id: Optional[uuid.UUID] = None
    dimensions: Optional[dict[str, Any]] = None
    metadata: Optional[dict[str, Any]] = None

    @validator('period_end')
    def validate_period(cls, v, values):
        if 'period_start' in values and v <= values['period_start']:
            raise ValueError('period_end must be after period_start')
        return v


class AgentMetricsResponse(BaseModel):
    """Schema for agent metrics response."""
    id: uuid.UUID
    org_id: uuid.UUID
    user_id: Optional[uuid.UUID]
    metric_type: MetricTypeEnum
    metric_name: str
    metric_value: float
    metric_unit: Optional[str]
    aggregation_period: AggregationPeriodEnum
    period_start: datetime
    period_end: datetime
    dimensions: dict[str, Any]
    recorded_at: datetime
    metadata: dict[str, Any]

    class Config:
        from_attributes = True


# Query Schemas
class AgentTaskQuery(BaseModel):
    """Schema for querying agent tasks."""
    status: Optional[TaskStatusEnum] = None
    user_id: Optional[uuid.UUID] = None
    from_date: Optional[datetime] = None
    to_date: Optional[datetime] = None
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class ExecutionHistoryQuery(BaseModel):
    """Schema for querying execution history."""
    task_id: Optional[uuid.UUID] = None
    tool_id: Optional[str] = None
    status: Optional[str] = None
    from_date: Optional[datetime] = None
    to_date: Optional[datetime] = None
    include_steps: bool = False
    include_executions: bool = False
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class ApprovalQuery(BaseModel):
    """Schema for querying approval requests."""
    status: Optional[ApprovalStatusEnum] = None
    requested_by_id: Optional[uuid.UUID] = None
    from_date: Optional[datetime] = None
    to_date: Optional[datetime] = None
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class MemoryQuery(BaseModel):
    """Schema for querying agent memory."""
    task_id: Optional[uuid.UUID] = None
    memory_type: Optional[MemoryTypeEnum] = None
    key: Optional[str] = None
    min_importance: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class MetricsQuery(BaseModel):
    """Schema for querying agent metrics."""
    metric_type: Optional[MetricTypeEnum] = None
    metric_name: Optional[str] = None
    user_id: Optional[uuid.UUID] = None
    aggregation_period: Optional[AggregationPeriodEnum] = None
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None
    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


# Response wrappers
class PaginatedResponse(BaseModel, Generic[T]):
    """Generic paginated response wrapper."""
    items: List[T]
    total: int
    limit: int
    offset: int


class ExecutionHistoryResponse(BaseModel):
    """Schema for execution history response."""
    task: AgentTaskResponse
    execution_plan: Optional[ExecutionPlanResponse] = None
    steps: List[PlanStepResponse] = []
    executions: List[ToolExecutionResponse] = []
    approvals: List[ApprovalRequestResponse] = []


class CostSummaryResponse(BaseModel):
    """Schema for cost summary response."""
    total_cost: Decimal
    tool_costs: dict[str, Decimal]
    llm_cost: Decimal
    time_period: dict[str, datetime]
    cost_by_user: Optional[dict[uuid.UUID, Decimal]] = None
    cost_by_tool: Optional[dict[str, Decimal]] = None


class PerformanceMetricsResponse(BaseModel):
    """Schema for performance metrics response."""
    total_tasks: int
    completed_tasks: int
    failed_tasks: int
    avg_duration_ms: float
    avg_cost_per_task: Decimal
    success_rate: float
    avg_steps_per_task: float
    time_period: dict[str, datetime]


class ReplayRequest(BaseModel):
    """Schema for replaying execution."""
    task_id: uuid.UUID
    replay_options: Optional[dict[str, Any]] = None


class ReplayResponse(BaseModel):
    """Schema for replay response."""
    replay_task_id: uuid.UUID
    original_task_id: uuid.UUID
    replay_steps: List[dict[str, Any]]
    replay_mode: str
    created_at: datetime