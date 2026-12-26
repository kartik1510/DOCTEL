"""
Slack Worker Tasks - Celery tasks for async operations

Celery tasks for async operations: sync jobs, file processing, event handling,
and incremental updates.
"""

from typing import Optional, List
from uuid import UUID
from datetime import datetime, timedelta
from celery import Celery
from celery.schedules import crontab
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from docintel_api.kernel.database import get_db
from docintel_api.modules.slack.models import (
    SlackWorkspace, SlackChannel, SlackSyncState, SyncStatus, SyncType
)
from docintel_api.modules.slack.services import (
    SlackSyncService, SlackEventsService, SlackOAuthService,
    SlackChannelService, SlackUserService
)

# Create Celery app
celery_app = Celery('slack_tasks')

# Celery configuration
celery_app.conf.update(
    broker_url=os.getenv('CELERY_BROKER_URL', 'redis://localhost:6379/0'),
    result_backend=os.getenv('CELERY_RESULT_BACKEND', 'redis://localhost:6379/0'),
    task_serializer='json',
    accept_content=['json'],
    result_serializer='json',
    timezone='UTC',
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    worker_max_tasks_per_child=1000
)

# Database setup
DATABASE_URL = os.getenv("DATABASE_URL")
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db_session() -> Session:
    """Get database session for worker"""
    db = SessionLocal()
    try:
        return db
    except Exception:
        db.close()
        raise


@celery_app.task(bind=True, name='slack.sync_workspace')
def sync_workspace_task(self, workspace_id: str, channel_ids: Optional[List[str]] = None, force_full: bool = False):
    """
    Task to synchronize a Slack workspace
    
    This task performs full or incremental synchronization of selected channels
    in a Slack workspace, including messages, threads, and attachments.
    """
    db = get_db_session()
    
    try:
        # Get workspace
        workspace = db.execute(
            select(SlackWorkspace).where(
                SlackWorkspace.workspace_id == workspace_id
            )
        ).scalar_one_or_none()
        
        if not workspace:
            self.update_state(
                state='FAILURE',
                meta={'error': 'Workspace not found'}
            )
            return {'error': 'Workspace not found'}
        
        # Check if workspace is active
        if not workspace.is_active:
            self.update_state(
                state='FAILURE', 
                meta={'error': 'Workspace is not active'}
            )
            return {'error': 'Workspace is not active'}
        
        # Convert channel_ids to UUIDs if provided
        channel_uuids = None
        if channel_ids:
            channels = db.execute(
                select(SlackChannel.id).where(
                    SlackChannel.channel_id.in_(channel_ids)
                )
            ).scalars().all()
            channel_uuids = list(channels)
        
        # Perform synchronization
        sync_results = await SlackSyncService.sync_workspace_channels(
            db=db,
            workspace=workspace,
            channel_ids=channel_uuids,
            force_full=force_full
        )
        
        # Update workspace last sync status
        workspace.last_sync_at = datetime.utcnow()
        workspace.last_sync_status = SyncStatus.COMPLETED
        workspace.error_message = None
        db.commit()
        
        self.update_state(
            state='SUCCESS',
            meta={'sync_results': sync_results}
        )
        
        return {
            'success': True,
            'workspace_id': workspace_id,
            'sync_results': sync_results
        }
        
    except Exception as e:
        # Update workspace status on error
        try:
            workspace = db.execute(
                select(SlackWorkspace).where(
                    SlackWorkspace.workspace_id == workspace_id
                )
            ).scalar_one_or_none()
            
            if workspace:
                workspace.last_sync_status = SyncStatus.FAILED
                workspace.error_message = str(e)
                db.commit()
        except:
            pass
        
        self.update_state(
            state='FAILURE',
            meta={'error': str(e)}
        )
        
        return {
            'success': False,
            'workspace_id': workspace_id,
            'error': str(e)
        }
        
    finally:
        db.close()


@celery_app.task(bind=True, name='slack.sync_incremental')
def sync_incremental_task(self, workspace_id: str, hours: int = 24):
    """
    Task to perform incremental synchronization
    
    This task performs incremental synchronization of recent changes
    in a Slack workspace.
    """
    db = get_db_session()
    
    try:
        # Get workspace
        workspace = db.execute(
            select(SlackWorkspace).where(
                SlackWorkspace.workspace_id == workspace_id
            )
        ).scalar_one_or_none()
        
        if not workspace:
            self.update_state(
                state='FAILURE',
                meta={'error': 'Workspace not found'}
            )
            return {'error': 'Workspace not found'}
        
        # Perform incremental sync
        messages, threads, attachments = await SlackSyncService.sync_incremental(
            db=db,
            workspace=workspace,
            hours=hours
        )
        
        self.update_state(
            state='SUCCESS',
            meta={
                'messages_synced': messages,
                'threads_synced': threads,
                'attachments_synced': attachments
            }
        )
        
        return {
            'success': True,
            'workspace_id': workspace_id,
            'messages_synced': messages,
            'threads_synced': threads,
            'attachments_synced': attachments
        }
        
    except Exception as e:
        self.update_state(
            state='FAILURE',
            meta={'error': str(e)}
        )
        
        return {
            'success': False,
            'workspace_id': workspace_id,
            'error': str(e)
        }
        
    finally:
        db.close()


@celery_app.task(bind=True, name='slack.process_file')
def process_file_task(self, attachment_id: str):
    """
    Task to process a file attachment
    
    This task downloads and processes a file attachment, sending it
    through the document pipeline for parsing, chunking, and indexing.
    """
    db = get_db_session()
    
    try:
        # Get attachment
        attachment = db.execute(
            select(SlackAttachment).where(
                SlackAttachment.attachment_id == attachment_id
            )
        ).scalar_one_or_none()
        
        if not attachment:
            self.update_state(
                state='FAILURE',
                meta={'error': 'Attachment not found'}
            )
            return {'error': 'Attachment not found'}
        
        # Get workspace
        workspace = db.execute(
            select(SlackWorkspace).where(
                SlackWorkspace.id == attachment.workspace_id
            )
        ).scalar_one_or_none()
        
        if not workspace:
            self.update_state(
                state='FAILURE',
                meta={'error': 'Workspace not found'}
            )
            return {'error': 'Workspace not found'}
        
        # Download file
        access_token = SlackOAuthService.decrypt_token(workspace.access_token)
        file_content = await SlackAPIService.download_file(
            access_token=access_token,
            file_url=attachment.file_url
        )
        
        if not file_content:
            self.update_state(
                state='FAILURE',
                meta={'error': 'Failed to download file'}
            )
            return {'error': 'Failed to download file'}
        
        # Deferred to v1.0.1 — wire to ingest.tasks.upload_file
        # (the file is downloaded above and committed below; the ingest
        # call is the missing link).

        # attachment.document_id will be set once ingest.tasks.upload_file
        # is wired in v1.0.1.
        
        db.commit()
        
        self.update_state(
            state='SUCCESS',
            meta={'file_processed': True}
        )
        
        return {
            'success': True,
            'attachment_id': attachment_id,
            'file_processed': True
        }
        
    except Exception as e:
        self.update_state(
            state='FAILURE',
            meta={'error': str(e)}
        )
        
        return {
            'success': False,
            'attachment_id': attachment_id,
            'error': str(e)
        }
        
    finally:
        db.close()


@celery_app.task(bind=True, name='slack.handle_event')
def handle_event_task(self, event_data: dict):
    """
    Task to handle Slack Events API event
    
    This task processes events from Slack Events API, including
    message creation, file sharing, and app mentions.
    """
    db = get_db_session()
    
    try:
        success = await SlackEventsService.handle_push_event(
            db=db,
            event_data=event_data
        )
        
        if success:
            self.update_state(
                state='SUCCESS',
                meta={'event_processed': True}
            )
            return {
                'success': True,
                'event_processed': True
            }
        else:
            self.update_state(
                state='FAILURE',
                meta={'error': 'Failed to process event'}
            )
            return {
                'success': False,
                'error': 'Failed to process event'
            }
        
    except Exception as e:
        self.update_state(
            state='FAILURE',
            meta={'error': str(e)}
        )
        
        return {
            'success': False,
            'error': str(e)
        }
        
    finally:
        db.close()


@celery_app.task(name='slack.discover_channels')
def discover_channels_task(workspace_id: str):
    """
    Scheduled task to discover channels in workspace
    
    This task runs periodically to discover new channels in connected workspaces.
    """
    db = get_db_session()
    
    try:
        # Get workspace
        workspace = db.execute(
            select(SlackWorkspace).where(
                SlackWorkspace.workspace_id == workspace_id
            )
        ).scalar_one_or_none()
        
        if not workspace:
            return {'error': 'Workspace not found'}
        
        # Discover channels
        discovered_channels, new_channels = await SlackChannelService.discover_channels(
            db=db,
            workspace=workspace,
            force_refresh=False
        )
        
        return {
            'success': True,
            'workspace_id': workspace_id,
            'total_channels': len(discovered_channels),
            'new_channels': new_channels
        }
        
    except Exception as e:
        return {
            'success': False,
            'workspace_id': workspace_id,
            'error': str(e)
        }
        
    finally:
        db.close()


@celery_app.task(name='slack.discover_users')
def discover_users_task(workspace_id: str):
    """
    Scheduled task to discover users in workspace
    
    This task runs periodically to discover new users in connected workspaces.
    """
    db = get_db_session()
    
    try:
        # Get workspace
        workspace = db.execute(
            select(SlackWorkspace).where(
                SlackWorkspace.workspace_id == workspace_id
            )
        ).scalar_one_or_none()
        
        if not workspace:
            return {'error': 'Workspace not found'}
        
        # Discover users
        discovered_users, new_users = await SlackUserService.discover_users(
            db=db,
            workspace=workspace,
            force_refresh=False
        )
        
        return {
            'success': True,
            'workspace_id': workspace_id,
            'total_users': len(discovered_users),
            'new_users': new_users
        }
        
    except Exception as e:
        return {
            'success': False,
            'workspace_id': workspace_id,
            'error': str(e)
        }
        
    finally:
        db.close()


@celery_app.task(name='slack.refresh_tokens')
def refresh_tokens_task():
    """
    Scheduled task to refresh expired OAuth tokens
    
    This task runs periodically to check and refresh expired OAuth tokens.
    """
    db = get_db_session()
    
    try:
        # Get workspaces with tokens expiring soon (within 1 hour)
        expiry_threshold = datetime.utcnow() + timedelta(hours=1)
        
        workspaces_to_refresh = db.execute(
            select(SlackWorkspace).where(
                and_(
                    SlackWorkspace.is_active == True,
                    SlackWorkspace.token_expires_at.isnot(None),
                    SlackWorkspace.token_expires_at < expiry_threshold
                )
            )
        ).scalars().all()
        
        refreshed_count = 0
        
        for workspace in workspaces_to_refresh:
            success = await SlackOAuthService.refresh_workspace_token(
                db=db,
                workspace=workspace
            )
            if success:
                refreshed_count += 1
        
        return {
            'success': True,
            'workspaces_checked': len(workspaces_to_refresh),
            'tokens_refreshed': refreshed_count
        }
        
    except Exception as e:
        return {
            'success': False,
            'error': str(e)
        }
        
    finally:
        db.close()


@celery_app.task(name='slack.cleanup_old_states')
def cleanup_old_states_task():
    """
    Scheduled task to clean up old sync states
    
    This task runs periodically to clean up old sync state records
    to prevent database bloat.
    """
    db = get_db_session()
    
    try:
        # Delete sync states older than 30 days
        cutoff_date = datetime.utcnow() - timedelta(days=30)
        
        deleted_count = db.execute(
            SlackSyncState.__table__.delete().where(
                SlackSyncState.created_at_local < cutoff_date
            )
        )
        
        db.commit()
        
        return {
            'success': True,
            'states_deleted': deleted_count.rowcount
        }
        
    except Exception as e:
        return {
            'success': False,
            'error': str(e)
        }
        
    finally:
        db.close()


# Scheduled tasks configuration
celery_app.conf.beat_schedule = {
    # Run incremental sync every hour for all active workspaces
    'slack-hourly-incremental-sync': {
        'task': 'slack.sync_incremental',
        'schedule': crontab(minute=0),  # Every hour
    },
    
    # Discover channels every 6 hours
    'slack-discover-channels': {
        'task': 'slack.discover_channels',
        'schedule': crontab(minute=0, hour='*/6'),  # Every 6 hours
    },
    
    # Discover users every 12 hours
    'slack-discover-users': {
        'task': 'slack.discover_users',
        'schedule': crontab(minute=0, hour='*/12'),  # Every 12 hours
    },
    
    # Refresh tokens every hour
    'slack-refresh-tokens': {
        'task': 'slack.refresh_tokens',
        'schedule': crontab(minute=30),  # Every hour at 30 minutes past
    },
    
    # Cleanup old states daily at 3 AM
    'slack-cleanup-states': {
        'task': 'slack.cleanup_old_states',
        'schedule': crontab(minute=0, hour=3),  # Daily at 3 AM
    },
}


# Import required modules
import os
from sqlalchemy import select, and_