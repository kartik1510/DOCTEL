"""
Jira and Confluence Database Migration

Database migration for Sprint 15 Jira & Confluence MCP Connectors.
Creates all necessary tables, indexes, and constraints for both connectors.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers
revision = '0015_jira_confluence'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade():
    """Create Jira and Confluence database tables"""
    
    # ============================================================================
    # JIRA TABLES
    # ============================================================================
    
    # Create jira_workspaces table
    op.create_table(
        'jira_workspaces',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', sa.String(50), unique=True, nullable=False, index=True),
        sa.Column('workspace_name', sa.String(255), nullable=False),
        sa.Column('workspace_url', sa.String(512)),
        sa.Column('cloud_id', sa.String(100)),
        sa.Column('access_token', sa.Text, nullable=False),
        sa.Column('refresh_token', sa.Text),
        sa.Column('token_expires_at', sa.DateTime()),
        sa.Column('scopes', postgresql.JSONB),
        sa.Column('avatar_url', sa.String(512)),
        sa.Column('timezone', sa.String(50)),
        sa.Column('locale', sa.String(10)),
        sa.Column('is_active', sa.Boolean(), default=True, nullable=False),
        sa.Column('connection_status', sa.String(50), default='connected'),
        sa.Column('last_sync_at', sa.DateTime()),
        sa.Column('last_sync_status', sa.String(50)),
        sa.Column('sync_frequency', sa.Integer(), default=24),
        sa.Column('sync_enabled', sa.Boolean(), default=True),
        sa.Column('error_message', sa.Text()),
        sa.Column('error_count', sa.Integer(), default=0),
        sa.Column('last_error_at', sa.DateTime()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint('sync_frequency > 0', name='check_sync_frequency_positive'),
        sa.Index('ix_jira_workspaces_org_active', 'org_id', 'is_active'),
        sa.Index('ix_jira_workspaces_last_sync', 'last_sync_at')
    )
    
    # Create jira_projects table
    op.create_table(
        'jira_projects',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', sa.String(50), nullable=False),
        sa.Column('project_key', sa.String(20), nullable=False),
        sa.Column('project_name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text()),
        sa.Column('project_type_key', sa.String(50)),
        sa.Column('url', sa.String(512)),
        sa.Column('avatar_url', sa.String(512)),
        sa.Column('lead_account_id', sa.String(50)),
        sa.Column('lead_name', sa.String(255)),
        sa.Column('lead_email', sa.String(255)),
        sa.Column('is_selected', sa.Boolean(), default=False, nullable=False),
        sa.Column('issue_count', sa.Integer(), default=0),
        sa.Column('last_issue_sync_at', sa.DateTime()),
        sa.Column('sync_enabled', sa.Boolean(), default=True),
        sa.Column('insight', postgresql.JSONB),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'project_id', name='uq_jira_project_workspace'),
        sa.UniqueConstraint('workspace_id', 'project_key', name='uq_jira_project_key'),
        sa.Index('ix_jira_projects_org_selected', 'org_id', 'is_selected'),
        sa.Index('ix_jira_projects_last_sync', 'last_issue_sync_at')
    )
    
    # Create jira_boards table
    op.create_table(
        'jira_boards',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_projects.id', ondelete='CASCADE')),
        sa.Column('board_id', sa.String(50), nullable=False),
        sa.Column('board_name', sa.String(255), nullable=False),
        sa.Column('board_type', sa.String(20), nullable=False),  # 'scrum' or 'kanban'
        sa.Column('url', sa.String(512)),
        sa.Column('description', sa.Text()),
        sa.Column('is_selected', sa.Boolean(), default=False, nullable=False),
        sa.Column('column_config', postgresql.JSONB),
        sa.Column('filter_config', postgresql.JSONB),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'board_id', name='uq_jira_board_workspace'),
        sa.Index('ix_jira_boards_org_selected', 'org_id', 'is_selected'),
        sa.Index('ix_jira_boards_project', 'project_id')
    )
    
    # Create jira_issues table
    op.create_table(
        'jira_issues',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_projects.id', ondelete='CASCADE')),
        sa.Column('board_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_boards.id', ondelete='SET NULL')),
        sa.Column('issue_id', sa.String(50), nullable=False),
        sa.Column('issue_key', sa.String(50), nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('description', sa.Text()),
        sa.Column('issue_type', sa.String(50)),  # story, bug, task, epic, sub-task
        sa.Column('priority', sa.String(50)),  # highest, high, medium, low, lowest
        sa.Column('status', sa.String(50)),  # backlog, in_progress, done, etc.
        sa.Column('assignee_account_id', sa.String(50)),
        sa.Column('assignee_name', sa.String(255)),
        sa.Column('assignee_email', sa.String(255)),
        sa.Column('reporter_account_id', sa.String(50)),
        sa.Column('reporter_name', sa.String(255)),
        sa.Column('reporter_email', sa.String(255)),
        sa.Column('created_date', sa.DateTime()),
        sa.Column('updated_date', sa.DateTime()),
        sa.Column('due_date', sa.DateTime()),
        sa.Column('resolution_date', sa.DateTime()),
        sa.Column('story_points', sa.Float()),
        sa.Column('original_estimate', sa.Float()),
        sa.Column('remaining_estimate', sa.Float()),
        sa.Column('time_spent', sa.Float()),
        sa.Column('labels', postgresql.JSONB),
        sa.Column('components', postgresql.JSONB),
        sa.Column('custom_fields', postgresql.JSONB),
        sa.Column('environment', sa.Text()),
        sa.Column('parent_issue_id', sa.String(50)),
        sa.Column('parent_issue_key', sa.String(50)),
        sa.Column('epic_key', sa.String(50)),
        sa.Column('epic_name', sa.String(255)),
        sa.Column('sprint_name', sa.String(255)),
        sa.Column('sprint_id', sa.String(50)),
        sa.Column('attachments_count', sa.Integer(), default=0),
        sa.Column('comments_count', sa.Integer(), default=0),
        sa.Column('worklogs_count', sa.Integer(), default=0),
        sa.Column('subtasks_count', sa.Integer(), default=0),
        sa.Column('document_id', postgresql.UUID(as_uuid=True)),
        sa.Column('is_synced', sa.Boolean(), default=False),
        sa.Column('last_sync_at', sa.DateTime()),
        sa.Column('search_vector', sa.String()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'issue_id', name='uq_jira_issue_workspace'),
        sa.UniqueConstraint('workspace_id', 'issue_key', name='uq_jira_issue_key'),
        sa.Index('ix_jira_issues_org_project', 'org_id', 'project_id'),
        sa.Index('ix_jira_issues_status', 'status'),
        sa.Index('ix_jira_issues_type', 'issue_type'),
        sa.Index('ix_jira_issues_assignee', 'assignee_account_id'),
        sa.Index('ix_jira_issues_updated', 'updated_date'),
        sa.Index('ix_jira_issues_created', 'created_date'),
        sa.Index('ix_jira_issues_synced', 'is_synced')
    )
    
    # Create jira_comments table
    op.create_table(
        'jira_comments',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('issue_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_issues.id', ondelete='CASCADE'), nullable=False),
        sa.Column('comment_id', sa.String(50), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('author_account_id', sa.String(50), nullable=False),
        sa.Column('author_name', sa.String(255), nullable=False),
        sa.Column('author_email', sa.String(255)),
        sa.Column('created_date', sa.DateTime(), nullable=False),
        sa.Column('updated_date', sa.DateTime()),
        sa.Column('is_internal', sa.Boolean(), default=False),
        sa.Column('search_vector', sa.String()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'comment_id', name='uq_jira_comment_workspace'),
        sa.UniqueConstraint('issue_id', 'comment_id', name='uq_jira_comment_issue'),
        sa.Index('ix_jira_comments_issue', 'issue_id'),
        sa.Index('ix_jira_comments_author', 'author_account_id'),
        sa.Index('ix_jira_comments_created', 'created_date')
    )
    
    # Create jira_attachments table
    op.create_table(
        'jira_attachments',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('issue_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_issues.id', ondelete='CASCADE'), nullable=False),
        sa.Column('attachment_id', sa.String(50), nullable=False),
        sa.Column('filename', sa.String(512), nullable=False),
        sa.Column('content_type', sa.String(100)),
        sa.Column('size', sa.Integer()),
        sa.Column('url', sa.String(512), nullable=False),
        sa.Column('download_url', sa.String(512)),
        sa.Column('thumbnail_url', sa.String(512)),
        sa.Column('author_account_id', sa.String(50), nullable=False),
        sa.Column('author_name', sa.String(255), nullable=False),
        sa.Column('author_email', sa.String(255)),
        sa.Column('created_date', sa.DateTime(), nullable=False),
        sa.Column('document_id', postgresql.UUID(as_uuid=True)),
        sa.Column('is_processed', sa.Boolean(), default=False),
        sa.Column('processing_status', sa.String(50)),
        sa.Column('processing_error', sa.Text()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'attachment_id', name='uq_jira_attachment_workspace'),
        sa.UniqueConstraint('issue_id', 'attachment_id', name='uq_jira_attachment_issue'),
        sa.Index('ix_jira_attachments_issue', 'issue_id'),
        sa.Index('ix_jira_attachments_processed', 'is_processed'),
        sa.Index('ix_jira_attachments_document', 'document_id')
    )
    
    # Create jira_worklogs table
    op.create_table(
        'jira_worklogs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('issue_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_issues.id', ondelete='CASCADE'), nullable=False),
        sa.Column('worklog_id', sa.String(50), nullable=False),
        sa.Column('time_spent', sa.String(50)),
        sa.Column('time_spent_seconds', sa.Integer()),
        sa.Column('started_date', sa.DateTime(), nullable=False),
        sa.Column('author_account_id', sa.String(50), nullable=False),
        sa.Column('author_name', sa.String(255), nullable=False),
        sa.Column('author_email', sa.String(255)),
        sa.Column('comment', sa.Text()),
        sa.Column('created_date', sa.DateTime(), nullable=False),
        sa.Column('updated_date', sa.DateTime()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'worklog_id', name='uq_jira_worklog_workspace'),
        sa.UniqueConstraint('issue_id', 'worklog_id', name='uq_jira_worklog_issue'),
        sa.Index('ix_jira_worklogs_issue', 'issue_id'),
        sa.Index('ix_jira_worklogs_author', 'author_account_id'),
        sa.Index('ix_jira_worklogs_started', 'started_date')
    )
    
    # Create jira_users table
    op.create_table(
        'jira_users',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('account_id', sa.String(50), nullable=False),
        sa.Column('display_name', sa.String(255), nullable=False),
        sa.Column('email', sa.String(255)),
        sa.Column('timezone', sa.String(50)),
        sa.Column('locale', sa.String(10)),
        sa.Column('avatar_url', sa.String(512)),
        sa.Column('is_active', sa.Boolean(), default=True, nullable=False),
        sa.Column('internal_user_id', postgresql.UUID(as_uuid=True)),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'account_id', name='uq_jira_user_workspace'),
        sa.Index('ix_jira_users_email', 'email'),
        sa.Index('ix_jira_users_internal', 'internal_user_id'),
        sa.CheckConstraint("email IS NULL OR email LIKE '%@%'", name='check_jira_user_email_format')
    )
    
    # Create jira_sync_states table
    op.create_table(
        'jira_sync_states',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('jira_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('sync_type', sa.String(20), nullable=False),  # initial, incremental, realtime
        sa.Column('status', sa.String(20), nullable=False),  # not_started, in_progress, completed, failed
        sa.Column('started_at', sa.DateTime(), nullable=False),
        sa.Column('completed_at', sa.DateTime()),
        sa.Column('estimated_completion', sa.DateTime()),
        sa.Column('projects_synced', sa.Integer(), default=0),
        sa.Column('boards_synced', sa.Integer(), default=0),
        sa.Column('issues_synced', sa.Integer(), default=0),
        sa.Column('comments_synced', sa.Integer(), default=0),
        sa.Column('attachments_synced', sa.Integer(), default=0),
        sa.Column('worklogs_synced', sa.Integer(), default=0),
        sa.Column('users_synced', sa.Integer(), default=0),
        sa.Column('total_items', sa.Integer()),
        sa.Column('processed_items', sa.Integer(), default=0),
        sa.Column('progress_percentage', sa.Integer(), default=0),
        sa.Column('errors_count', sa.Integer(), default=0),
        sa.Column('last_cursor', sa.String()),
        sa.Column('error_message', sa.Text()),
        sa.Column('retry_count', sa.Integer(), default=0),
        sa.Column('metadata', postgresql.JSONB),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Index('ix_jira_sync_states_workspace', 'workspace_id'),
        sa.Index('ix_jira_sync_states_status', 'status'),
        sa.Index('ix_jira_sync_states_started', 'started_at'),
        sa.Index('ix_jira_sync_states_type_status', 'sync_type', 'status')
    )
    
    # ============================================================================
    # CONFLUENCE TABLES
    # ============================================================================
    
    # Create confluence_workspaces table
    op.create_table(
        'confluence_workspaces',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', sa.String(50), unique=True, nullable=False, index=True),
        sa.Column('workspace_name', sa.String(255), nullable=False),
        sa.Column('workspace_url', sa.String(512)),
        sa.Column('cloud_id', sa.String(100)),
        sa.Column('access_token', sa.Text(), nullable=False),
        sa.Column('refresh_token', sa.Text()),
        sa.Column('token_expires_at', sa.DateTime()),
        sa.Column('scopes', postgresql.JSONB),
        sa.Column('avatar_url', sa.String(512)),
        sa.Column('timezone', sa.String(50)),
        sa.Column('locale', sa.String(10)),
        sa.Column('is_active', sa.Boolean(), default=True, nullable=False),
        sa.Column('connection_status', sa.String(50), default='connected'),
        sa.Column('last_sync_at', sa.DateTime()),
        sa.Column('last_sync_status', sa.String(50)),
        sa.Column('sync_frequency', sa.Integer(), default=24),
        sa.Column('sync_enabled', sa.Boolean(), default=True),
        sa.Column('error_message', sa.Text()),
        sa.Column('error_count', sa.Integer(), default=0),
        sa.Column('last_error_at', sa.DateTime()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint('sync_frequency > 0', name='check_confluence_sync_frequency_positive'),
        sa.Index('ix_confluence_workspaces_org_active', 'org_id', 'is_active'),
        sa.Index('ix_confluence_workspaces_last_sync', 'last_sync_at')
    )
    
    # Create confluence_spaces table
    op.create_table(
        'confluence_spaces',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('space_id', sa.String(50), nullable=False),
        sa.Column('space_key', sa.String(20), nullable=False),
        sa.Column('space_name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text()),
        sa.Column('space_type', sa.String(20)),  # global, personal
        sa.Column('homepage_id', sa.String(50)),
        sa.Column('url', sa.String(512)),
        sa.Column('avatar_url', sa.String(512)),
        sa.Column('icon', postgresql.JSONB),
        sa.Column('is_selected', sa.Boolean(), default=False, nullable=False),
        sa.Column('pages_count', sa.Integer(), default=0),
        sa.Column('blog_posts_count', sa.Integer(), default=0),
        sa.Column('last_page_sync_at', sa.DateTime()),
        sa.Column('sync_enabled', sa.Boolean(), default=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'space_id', name='uq_confluence_space_workspace'),
        sa.UniqueConstraint('workspace_id', 'space_key', name='uq_confluence_space_key'),
        sa.Index('ix_confluence_spaces_org_selected', 'org_id', 'is_selected'),
        sa.Index('ix_confluence_spaces_last_sync', 'last_page_sync_at')
    )
    
    # Create confluence_pages table
    op.create_table(
        'confluence_pages',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('space_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_spaces.id', ondelete='CASCADE')),
        sa.Column('page_id', sa.String(50), nullable=False),
        sa.Column('page_title', sa.String(512), nullable=False),
        sa.Column('content', sa.Text()),
        sa.Column('content_format', sa.String(50), default='storage'),
        sa.Column('status', sa.String(50), default='current'),
        sa.Column('parent_page_id', sa.String(50)),
        sa.Column('parent_page_title', sa.String(512)),
        sa.Column('author_account_id', sa.String(50), nullable=False),
        sa.Column('author_name', sa.String(255), nullable=False),
        sa.Column('author_email', sa.String(255)),
        sa.Column('created_date', sa.DateTime(), nullable=False),
        sa.Column('updated_date', sa.DateTime(), nullable=False),
        sa.Column('version', sa.Integer(), default=1),
        sa.Column('labels', postgresql.JSONB),
        sa.Column('content_type', sa.String(50)),
        sa.Column('attachments_count', sa.Integer(), default=0),
        sa.Column('comments_count', sa.Integer(), default=0),
        sa.Column('child_pages_count', sa.Integer(), default=0),
        sa.Column('document_id', postgresql.UUID(as_uuid=True)),
        sa.Column('is_synced', sa.Boolean(), default=False),
        sa.Column('last_sync_at', sa.DateTime()),
        sa.Column('search_vector', sa.String()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'page_id', name='uq_confluence_page_workspace'),
        sa.Index('ix_confluence_pages_org_space', 'org_id', 'space_id'),
        sa.Index('ix_confluence_pages_status', 'status'),
        sa.Index('ix_confluence_pages_updated', 'updated_date'),
        sa.Index('ix_confluence_pages_created', 'created_date'),
        sa.Index('ix_confluence_pages_synced', 'is_synced'),
        sa.Index('ix_confluence_pages_parent', 'parent_page_id')
    )
    
    # Create confluence_blog_posts table
    op.create_table(
        'confluence_blog_posts',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('space_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_spaces.id', ondelete='CASCADE')),
        sa.Column('blog_id', sa.String(50), nullable=False),
        sa.Column('blog_title', sa.String(512), nullable=False),
        sa.Column('content', sa.Text()),
        sa.Column('content_format', sa.String(50), default='storage'),
        sa.Column('author_account_id', sa.String(50), nullable=False),
        sa.Column('author_name', sa.String(255), nullable=False),
        sa.Column('author_email', sa.String(255)),
        sa.Column('created_date', sa.DateTime(), nullable=False),
        sa.Column('updated_date', sa.DateTime(), nullable=False),
        sa.Column('version', sa.Integer(), default=1),
        sa.Column('labels', postgresql.JSONB),
        sa.Column('attachments_count', sa.Integer(), default=0),
        sa.Column('comments_count', sa.Integer(), default=0),
        sa.Column('document_id', postgresql.UUID(as_uuid=True)),
        sa.Column('is_synced', sa.Boolean(), default=False),
        sa.Column('search_vector', sa.String()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'blog_id', name='uq_confluence_blog_workspace'),
        sa.Index('ix_confluence_blogs_org_space', 'org_id', 'space_id'),
        sa.Index('ix_confluence_blogs_updated', 'updated_date'),
        sa.Index('ix_confluence_blogs_synced', 'is_synced')
    )
    
    # Create confluence_comments table
    op.create_table(
        'confluence_comments',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('page_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_pages.id', ondelete='CASCADE')),
        sa.Column('blog_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_blog_posts.id', ondelete='CASCADE')),
        sa.Column('comment_id', sa.String(50), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('content_format', sa.String(50), default='storage'),
        sa.Column('author_account_id', sa.String(50), nullable=False),
        sa.Column('author_name', sa.String(255), nullable=False),
        sa.Column('author_email', sa.String(255)),
        sa.Column('created_date', sa.DateTime(), nullable=False),
        sa.Column('updated_date', sa.DateTime()),
        sa.Column('is_internal', sa.Boolean(), default=False),
        sa.Column('search_vector', sa.String()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'comment_id', name='uq_confluence_comment_workspace'),
        sa.Index('ix_confluence_comments_page', 'page_id'),
        sa.Index('ix_confluence_comments_blog', 'blog_id'),
        sa.Index('ix_confluence_comments_author', 'author_account_id'),
        sa.Index('ix_confluence_comments_created', 'created_date')
    )
    
    # Create confluence_attachments table
    op.create_table(
        'confluence_attachments',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('page_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_pages.id', ondelete='CASCADE')),
        sa.Column('blog_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_blog_posts.id', ondelete='CASCADE')),
        sa.Column('attachment_id', sa.String(50), nullable=False),
        sa.Column('filename', sa.String(512), nullable=False),
        sa.Column('media_type', sa.String(100)),
        sa.Column('size', sa.Integer()),
        sa.Column('url', sa.String(512), nullable=False),
        sa.Column('download_url', sa.String(512)),
        sa.Column('thumbnail_url', sa.String(512)),
        sa.Column('author_account_id', sa.String(50), nullable=False),
        sa.Column('author_name', sa.String(255), nullable=False),
        sa.Column('author_email', sa.String(255)),
        sa.Column('created_date', sa.DateTime(), nullable=False),
        sa.Column('document_id', postgresql.UUID(as_uuid=True)),
        sa.Column('is_processed', sa.Boolean(), default=False),
        sa.Column('processing_status', sa.String(50)),
        sa.Column('processing_error', sa.Text()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'attachment_id', name='uq_confluence_attachment_workspace'),
        sa.Index('ix_confluence_attachments_page', 'page_id'),
        sa.Index('ix_confluence_attachments_blog', 'blog_id'),
        sa.Index('ix_confluence_attachments_processed', 'is_processed'),
        sa.Index('ix_confluence_attachments_document', 'document_id')
    )
    
    # Create confluence_users table
    op.create_table(
        'confluence_users',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('account_id', sa.String(50), nullable=False),
        sa.Column('display_name', sa.String(255), nullable=False),
        sa.Column('email', sa.String(255)),
        sa.Column('timezone', sa.String(50)),
        sa.Column('locale', sa.String(10)),
        sa.Column('avatar_url', sa.String(512)),
        sa.Column('is_active', sa.Boolean(), default=True, nullable=False),
        sa.Column('internal_user_id', postgresql.UUID(as_uuid=True)),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('workspace_id', 'account_id', name='uq_confluence_user_workspace'),
        sa.Index('ix_confluence_users_email', 'email'),
        sa.Index('ix_confluence_users_internal', 'internal_user_id'),
        sa.CheckConstraint("email IS NULL OR email LIKE '%@%'", name='check_confluence_user_email_format')
    )
    
    # Create confluence_sync_states table
    op.create_table(
        'confluence_sync_states',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('org_id', postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column('workspace_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('confluence_workspaces.id', ondelete='CASCADE'), nullable=False),
        sa.Column('sync_type', sa.String(20), nullable=False),  # initial, incremental, realtime
        sa.Column('status', sa.String(20), nullable=False),  # not_started, in_progress, completed, failed
        sa.Column('started_at', sa.DateTime(), nullable=False),
        sa.Column('completed_at', sa.DateTime()),
        sa.Column('estimated_completion', sa.DateTime()),
        sa.Column('spaces_synced', sa.Integer(), default=0),
        sa.Column('pages_synced', sa.Integer(), default=0),
        sa.Column('blog_posts_synced', sa.Integer(), default=0),
        sa.Column('comments_synced', sa.Integer(), default=0),
        sa.Column('attachments_synced', sa.Integer(), default=0),
        sa.Column('users_synced', sa.Integer(), default=0),
        sa.Column('total_items', sa.Integer()),
        sa.Column('processed_items', sa.Integer(), default=0),
        sa.Column('progress_percentage', sa.Integer(), default=0),
        sa.Column('errors_count', sa.Integer(), default=0),
        sa.Column('last_cursor', sa.String()),
        sa.Column('error_message', sa.Text()),
        sa.Column('retry_count', sa.Integer(), default=0),
        sa.Column('metadata', postgresql.JSONB),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Index('ix_confluence_sync_states_workspace', 'workspace_id'),
        sa.Index('ix_confluence_sync_states_status', 'status'),
        sa.Index('ix_confluence_sync_states_started', 'started_at'),
        sa.Index('ix_confluence_sync_states_type_status', 'sync_type', 'status')
    )


def downgrade():
    """Drop Jira and Confluence database tables"""
    
    # Drop Confluence tables
    op.drop_table('confluence_sync_states')
    op.drop_table('confluence_users')
    op.drop_table('confluence_attachments')
    op.drop_table('confluence_comments')
    op.drop_table('confluence_blog_posts')
    op.drop_table('confluence_pages')
    op.drop_table('confluence_spaces')
    op.drop_table('confluence_workspaces')
    
    # Drop Jira tables
    op.drop_table('jira_sync_states')
    op.drop_table('jira_users')
    op.drop_table('jira_worklogs')
    op.drop_table('jira_attachments')
    op.drop_table('jira_comments')
    op.drop_table('jira_issues')
    op.drop_table('jira_boards')
    op.drop_table('jira_projects')
    op.drop_table('jira_workspaces')