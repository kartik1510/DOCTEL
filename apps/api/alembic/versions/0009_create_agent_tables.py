"""create_agent_tables

Revision ID: 0009
Revises: 0008_enterprise_identity
Create Date: 2026-07-03 20:48:15.000000

Reordered (Sprint 9 fix-up): tables are created in dependency order so that
foreign keys resolve at creation time. Original order created ``agent_tasks``
before ``execution_plans`` even though ``agent_tasks.execution_plan_id`` FKs
``execution_plans.id``.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '0009'
down_revision = '0008_enterprise_identity'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create execution_plans table (no FK to other agent tables)
    op.create_table(
        'execution_plans',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('organizations.id'), nullable=False),
        sa.Column('goal', sa.Text(), nullable=False),
        sa.Column('reasoning', sa.Text(), nullable=False),
        sa.Column('total_steps', sa.Integer(), nullable=False),
        sa.Column('estimated_duration_ms', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('estimated_cost', postgresql.NUMERIC(10, 2), nullable=False, server_default='0.00'),
        sa.Column('required_approvals', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('plan_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('llm_model', sa.String(100), nullable=False),
        sa.Column('llm_tokens_used', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('metadata', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.CheckConstraint('total_steps >= 0', name='check_execution_plans_total_steps_non_negative'),
        sa.CheckConstraint('estimated_duration_ms >= 0', name='check_execution_plans_estimated_duration_non_negative'),
        sa.CheckConstraint('estimated_cost >= 0', name='check_execution_plans_estimated_cost_non_negative'),
    )

    # Create indexes for execution_plans
    op.create_index('idx_execution_plans_org_id', 'execution_plans', ['org_id'])
    op.create_index('idx_execution_plans_plan_hash', 'execution_plans', ['plan_hash'])
    op.create_index('idx_execution_plans_created_at', 'execution_plans', ['created_at'])

    # Create plan_steps table (FK -> execution_plans)
    op.create_table(
        'plan_steps',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('execution_plan_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('execution_plans.id'), nullable=False),
        sa.Column('step_index', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='pending'),
        sa.Column('action_type', sa.String(50), nullable=False),
        sa.Column('tool_id', sa.String(255), nullable=True),
        sa.Column('tool_name', sa.String(255), nullable=True),
        sa.Column('operation', sa.String(255), nullable=True),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('reasoning', sa.Text(), nullable=False),
        sa.Column('input_data', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.Column('output_data', postgresql.JSONB(), nullable=True),
        sa.Column('depends_on_steps', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('cost', postgresql.NUMERIC(10, 2), nullable=False, server_default='0.00'),
        sa.Column('retry_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('retry_strategy', sa.String(50), nullable=True),
        sa.Column('metadata', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.UniqueConstraint('execution_plan_id', 'step_index', name='uq_plan_steps_plan_index'),
        sa.CheckConstraint('duration_ms >= 0', name='check_plan_steps_duration_non_negative'),
        sa.CheckConstraint('cost >= 0', name='check_plan_steps_cost_non_negative'),
        sa.CheckConstraint('retry_count >= 0', name='check_plan_steps_retry_count_non_negative'),
    )

    # Create indexes for plan_steps
    op.create_index('idx_plan_steps_execution_plan_id', 'plan_steps', ['execution_plan_id'])
    op.create_index('idx_plan_steps_step_index', 'plan_steps', ['step_index'])
    op.create_index('idx_plan_steps_status', 'plan_steps', ['status'])

    # Create agent_policies table (no FK to other agent tables)
    op.create_table(
        'agent_policies',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('organizations.id'), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('policy_type', sa.String(50), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('priority', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('conditions', postgresql.JSONB(), nullable=False),
        sa.Column('actions', postgresql.JSONB(), nullable=False),
        sa.Column('applies_to_users', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('applies_to_roles', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('applies_to_tools', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('valid_from', sa.DateTime(timezone=True), nullable=True),
        sa.Column('valid_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('metadata', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.UniqueConstraint('org_id', 'name', name='uq_agent_policies_org_name'),
    )

    # Create indexes for agent_policies
    op.create_index('idx_agent_policies_org_id', 'agent_policies', ['org_id'])
    op.create_index('idx_agent_policies_policy_type', 'agent_policies', ['policy_type'])
    op.create_index('idx_agent_policies_enabled', 'agent_policies', ['enabled'])
    op.create_index('idx_agent_policies_priority', 'agent_policies', ['priority'])
    op.create_index('idx_agent_policies_valid_from', 'agent_policies', ['valid_from'])
    op.create_index('idx_agent_policies_valid_until', 'agent_policies', ['valid_until'])

    # Create agent_tasks table (FK -> execution_plans)
    op.create_table(
        'agent_tasks',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('organizations.id'), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('title', sa.String(255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('goal', sa.Text(), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='pending'),
        sa.Column('execution_plan_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('execution_plans.id'), nullable=True),
        sa.Column('current_step_index', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('steps_total', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('steps_completed', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('result', sa.Text(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('total_cost', postgresql.NUMERIC(10, 2), nullable=False, server_default='0.00'),
        sa.Column('total_duration_ms', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('metadata', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.CheckConstraint('total_cost >= 0', name='check_agent_tasks_total_cost_non_negative'),
        sa.CheckConstraint('total_duration_ms >= 0', name='check_agent_tasks_total_duration_non_negative'),
        sa.CheckConstraint('current_step_index >= 0', name='check_agent_tasks_current_step_index_non_negative'),
        sa.CheckConstraint('steps_total >= 0', name='check_agent_tasks_steps_total_non_negative'),
        sa.CheckConstraint('steps_completed >= 0', name='check_agent_tasks_steps_completed_non_negative'),
        sa.CheckConstraint('steps_completed <= steps_total', name='check_agent_tasks_steps_completed_le_total'),
    )

    # Create indexes for agent_tasks
    op.create_index('idx_agent_tasks_org_id', 'agent_tasks', ['org_id'])
    op.create_index('idx_agent_tasks_user_id', 'agent_tasks', ['user_id'])
    op.create_index('idx_agent_tasks_status', 'agent_tasks', ['status'])
    op.create_index('idx_agent_tasks_created_at', 'agent_tasks', ['created_at'])

    # Create approval_requests table (FK -> agent_tasks, agent_policies)
    op.create_table(
        'approval_requests',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('task_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_tasks.id'), nullable=False),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('organizations.id'), nullable=False),
        sa.Column('requested_by_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('title', sa.String(255), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='pending'),
        sa.Column('action_type', sa.String(50), nullable=False),
        sa.Column('tool_id', sa.String(255), nullable=True),
        sa.Column('tool_name', sa.String(255), nullable=True),
        sa.Column('operation', sa.String(255), nullable=True),
        sa.Column('input_data', postgresql.JSONB(), nullable=False),
        sa.Column('risk_level', sa.String(20), nullable=False),
        sa.Column('policy_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_policies.id'), nullable=True),
        sa.Column('required_approvers', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('received_approvals', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('decision', sa.String(20), nullable=True),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('decided_by_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('metadata', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.CheckConstraint('required_approvers >= 1', name='check_approval_requests_required_approvers_positive'),
        sa.CheckConstraint('received_approvals >= 0', name='check_approval_requests_received_approvals_non_negative'),
        sa.CheckConstraint('received_approvals <= required_approvers', name='check_approval_requests_received_le_required'),
    )

    # Create indexes for approval_requests
    op.create_index('idx_approval_requests_task_id', 'approval_requests', ['task_id'])
    op.create_index('idx_approval_requests_org_id', 'approval_requests', ['org_id'])
    op.create_index('idx_approval_requests_requested_by_id', 'approval_requests', ['requested_by_id'])
    op.create_index('idx_approval_requests_status', 'approval_requests', ['status'])
    op.create_index('idx_approval_requests_created_at', 'approval_requests', ['created_at'])
    op.create_index('idx_approval_requests_expires_at', 'approval_requests', ['expires_at'])
    op.create_index('idx_approval_requests_risk_level', 'approval_requests', ['risk_level'])

    # Create agent_tool_executions table (FK -> agent_tasks, plan_steps, approval_requests)
    op.create_table(
        'agent_tool_executions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('task_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_tasks.id'), nullable=False),
        sa.Column('step_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('plan_steps.id'), nullable=True),
        sa.Column('tool_id', sa.String(255), nullable=False),
        sa.Column('tool_name', sa.String(255), nullable=False),
        sa.Column('tool_category', sa.String(100), nullable=False),
        sa.Column('operation', sa.String(255), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('requires_approval', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('input_data', postgresql.JSONB(), nullable=False),
        sa.Column('output_data', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('cost', postgresql.NUMERIC(10, 2), nullable=False, server_default='0.00'),
        sa.Column('retry_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('timeout_seconds', sa.Integer(), nullable=False, server_default='300'),
        sa.Column('cancelled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('approval_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('approval_requests.id'), nullable=True),
        sa.Column('metadata', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.CheckConstraint('duration_ms >= 0', name='check_agent_tool_executions_duration_non_negative'),
        sa.CheckConstraint('cost >= 0', name='check_agent_tool_executions_cost_non_negative'),
        sa.CheckConstraint('timeout_seconds > 0', name='check_agent_tool_executions_timeout_positive'),
        sa.CheckConstraint('retry_count >= 0', name='check_agent_tool_executions_retry_count_non_negative'),
    )

    # Create indexes for agent_tool_executions
    op.create_index('idx_agent_tool_executions_task_id', 'agent_tool_executions', ['task_id'])
    op.create_index('idx_agent_tool_executions_tool_id', 'agent_tool_executions', ['tool_id'])
    op.create_index('idx_agent_tool_executions_status', 'agent_tool_executions', ['status'])
    op.create_index('idx_agent_tool_executions_created_at', 'agent_tool_executions', ['created_at'])
    op.create_index('idx_agent_tool_executions_approval_id', 'agent_tool_executions', ['approval_id'])

    # Create agent_memory table (FK -> agent_tasks)
    op.create_table(
        'agent_memory',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('task_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('agent_tasks.id'), nullable=False),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('organizations.id'), nullable=False),
        sa.Column('memory_type', sa.String(50), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('key', sa.String(255), nullable=True),
        sa.Column('metadata', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.Column('importance', sa.Float(), nullable=False, server_default='0.5'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('accessed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('task_id', 'key', name='uq_agent_memory_task_key'),
        sa.CheckConstraint('importance >= 0.0', name='check_agent_memory_importance_min'),
        sa.CheckConstraint('importance <= 1.0', name='check_agent_memory_importance_max'),
    )

    # Create indexes for agent_memory
    op.create_index('idx_agent_memory_task_id', 'agent_memory', ['task_id'])
    op.create_index('idx_agent_memory_org_id', 'agent_memory', ['org_id'])
    op.create_index('idx_agent_memory_type', 'agent_memory', ['memory_type'])
    op.create_index('idx_agent_memory_key', 'agent_memory', ['key'])
    op.create_index('idx_agent_memory_created_at', 'agent_memory', ['created_at'])
    op.create_index('idx_agent_memory_importance', 'agent_memory', ['importance'])

    # Create agent_metrics table (no FK to other agent tables)
    op.create_table(
        'agent_metrics',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('organizations.id'), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('metric_type', sa.String(50), nullable=False),
        sa.Column('metric_name', sa.String(255), nullable=False),
        sa.Column('metric_value', sa.Float(), nullable=False),
        sa.Column('metric_unit', sa.String(50), nullable=True),
        sa.Column('aggregation_period', sa.String(20), nullable=False),
        sa.Column('period_start', sa.DateTime(timezone=True), nullable=False),
        sa.Column('period_end', sa.DateTime(timezone=True), nullable=False),
        sa.Column('dimensions', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.Column('recorded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('metadata', postgresql.JSONB(), nullable=False, server_default='{}'),
        sa.UniqueConstraint('org_id', 'metric_type', 'metric_name', 'aggregation_period', 'period_start', name='uq_agent_metrics_org_type_name_period'),
    )

    # Create indexes for agent_metrics
    op.create_index('idx_agent_metrics_org_id', 'agent_metrics', ['org_id'])
    op.create_index('idx_agent_metrics_user_id', 'agent_metrics', ['user_id'])
    op.create_index('idx_agent_metrics_metric_type', 'agent_metrics', ['metric_type'])
    op.create_index('idx_agent_metrics_metric_name', 'agent_metrics', ['metric_name'])
    op.create_index('idx_agent_metrics_aggregation_period', 'agent_metrics', ['aggregation_period'])
    op.create_index('idx_agent_metrics_period_start', 'agent_metrics', ['period_start'])
    op.create_index('idx_agent_metrics_recorded_at', 'agent_metrics', ['recorded_at'])


def downgrade() -> None:
    # Drop tables in reverse dependency order
    op.drop_table('agent_metrics')
    op.drop_table('agent_memory')
    op.drop_table('agent_tool_executions')
    op.drop_table('approval_requests')
    op.drop_table('agent_tasks')
    op.drop_table('agent_policies')
    op.drop_table('plan_steps')
    op.drop_table('execution_plans')