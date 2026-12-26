"""Memory Service.

Per Sprint 13 requirements for Agent Memory (session only).
Implements session-scoped memory management for conversation context,
task context, tool outputs, and intermediate reasoning state.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Optional, List, Dict
from enum import Enum

from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from docintel_api.modules.agents.models import (
    AgentMemory, AgentTask,
)
from docintel_api.modules.agents.schemas import (
    AgentMemoryCreate, AgentMemoryUpdate, AgentMemoryResponse,
    MemoryQuery,
)

logger = logging.getLogger(__name__)


class MemoryService:
    """Service for managing session-scoped agent memory."""
    
    def __init__(self, db: AsyncSession) -> None:
        """Initialize memory service."""
        self.db = db
    
    async def create_memory(
        self,
        memory_data: AgentMemoryCreate,
        org_id: str,
    ) -> AgentMemory:
        """Create a new memory entry.
        
        Args:
            memory_data: Memory creation data
            org_id: Organization ID for tenant isolation
            
        Returns:
            Created memory entry
        """
        logger.debug(f"Creating memory entry for task {memory_data.task_id}")
        
        # Verify task belongs to org
        task = await self._get_task(memory_data.task_id, org_id)
        if not task:
            raise ValueError(f"Task {memory_data.task_id} not found in org {org_id}")
        
        # Calculate expiration if specified
        expires_at = None
        if memory_data.expires_in_hours:
            expires_at = datetime.utcnow() + timedelta(hours=memory_data.expires_in_hours)
        
        # Create memory entry
        memory = AgentMemory(
            task_id=memory_data.task_id,
            org_id=org_id,
            memory_type=memory_data.memory_type,
            content=memory_data.content,
            key=memory_data.key,
            extra_metadata=memory_data.metadata or {},
            importance=memory_data.importance,
            expires_at=expires_at,
        )
        
        self.db.add(memory)
        await self.db.commit()
        await self.db.refresh(memory)
        
        logger.debug(f"Created memory entry {memory.id}")
        return memory
    
    async def get_memory(
        self,
        memory_id: str,
        org_id: str,
    ) -> Optional[AgentMemory]:
        """Get memory entry by ID."""
        result = await self.db.execute(
            select(AgentMemory).where(
                and_(
                    AgentMemory.id == memory_id,
                    AgentMemory.org_id == org_id,
                )
            )
        )
        memory = result.scalar_one_or_none()
        
        if memory:
            # Update access time
            memory.accessed_at = datetime.utcnow()
            await self.db.commit()
        
        return memory
    
    async def get_memory_by_key(
        self,
        task_id: str,
        key: str,
        org_id: str,
    ) -> Optional[AgentMemory]:
        """Get memory entry by task and key."""
        result = await self.db.execute(
            select(AgentMemory).where(
                and_(
                    AgentMemory.task_id == task_id,
                    AgentMemory.key == key,
                    AgentMemory.org_id == org_id,
                )
            )
        )
        memory = result.scalar_one_or_none()
        
        if memory:
            # Update access time
            memory.accessed_at = datetime.utcnow()
            await self.db.commit()
        
        return memory
    
    async def update_memory(
        self,
        memory_id: str,
        memory_data: AgentMemoryUpdate,
        org_id: str,
    ) -> Optional[AgentMemory]:
        """Update memory entry."""
        memory = await self.get_memory(memory_id, org_id)
        if not memory:
            return None
        
        # Update fields
        if memory_data.content is not None:
            memory.content = memory_data.content
        if memory_data.metadata is not None:
            memory.extra_metadata = memory_data.metadata
        if memory_data.importance is not None:
            memory.importance = memory_data.importance
        if memory_data.expires_in_hours is not None:
            memory.expires_at = datetime.utcnow() + timedelta(hours=memory_data.expires_in_hours)
        
        await self.db.commit()
        await self.db.refresh(memory)
        
        logger.debug(f"Updated memory entry {memory_id}")
        return memory
    
    async def delete_memory(
        self,
        memory_id: str,
        org_id: str,
    ) -> bool:
        """Delete memory entry."""
        memory = await self.get_memory(memory_id, org_id)
        if not memory:
            return False
        
        await self.db.delete(memory)
        await self.db.commit()
        
        logger.debug(f"Deleted memory entry {memory_id}")
        return True
    
    async def query_memory(
        self,
        query: MemoryQuery,
        org_id: str,
    ) -> List[AgentMemory]:
        """Query memory entries based on filters."""
        filters = [AgentMemory.org_id == org_id]
        
        if query.task_id:
            filters.append(AgentMemory.task_id == query.task_id)
        
        if query.memory_type:
            filters.append(AgentMemory.memory_type == query.memory_type)
        
        if query.key:
            filters.append(AgentMemory.key == query.key)
        
        if query.min_importance is not None:
            filters.append(AgentMemory.importance >= query.min_importance)
        
        # Only get non-expired memory
        filters.append(
            or_(
                AgentMemory.expires_at.is_(None),
                AgentMemory.expires_at > datetime.utcnow()
            )
        )
        
        result = await self.db.execute(
            select(AgentMemory)
            .where(and_(*filters))
            .order_by(AgentMemory.importance.desc(), AgentMemory.created_at.desc())
            .limit(query.limit)
            .offset(query.offset)
        )
        
        memories = result.scalars().all()
        
        # Update access times for queried memories
        for memory in memories:
            memory.accessed_at = datetime.utcnow()
        
        await self.db.commit()
        
        return memories
    
    async def get_task_memory(
        self,
        task_id: str,
        org_id: str,
    ) -> List[AgentMemory]:
        """Get all memory entries for a task."""
        filters = [
            AgentMemory.task_id == task_id,
            AgentMemory.org_id == org_id,
        ]
        
        if memory_type:
            filters.append(AgentMemory.memory_type == memory_type)
        
        # Only get non-expired memory
        filters.append(
            or_(
                AgentMemory.expires_at.is_(None),
                AgentMemory.expires_at > datetime.utcnow()
            )
        )
        
        result = await self.db.execute(
            select(AgentMemory)
            .where(and_(*filters))
            .order_by(AgentMemory.created_at)
        )
        
        return result.scalars().all()
    
    async def search_memory(
        self,
        task_id: str,
        search_term: str,
        org_id: str,
        limit: int = 10,
    ) -> List[AgentMemory]:
        """Search memory entries by content."""
        result = await self.db.execute(
            select(AgentMemory)
            .where(
                and_(
                    AgentMemory.task_id == task_id,
                    AgentMemory.org_id == org_id,
                    AgentMemory.content.ilike(f"%{search_term}%"),
                    or_(
                        AgentMemory.expires_at.is_(None),
                        AgentMemory.expires_at > datetime.utcnow()
                    )
                )
            )
            .order_by(AgentMemory.importance.desc())
            .limit(limit)
        )
        
        memories = result.scalars().all()
        
        # Update access times
        for memory in memories:
            memory.accessed_at = datetime.utcnow()
        
        await self.db.commit()
        
        return memories
    
    async def get_conversation_context(
        self,
        task_id: str,
        org_id: str,
        max_tokens: int = 2000,
    ) -> List[Dict[str, Any]]:
        """Get conversation context respecting token limits."""
        # Get all conversation memory
        memories = await self.get_task_memory(
            task_id, org_id, MemoryTypeEnum.CONVERSATION
        )
        
        # Build context respecting token limits
        context = []
        current_tokens = 0
        
        for memory in reversed(memories):  # Most recent first
            memory_tokens = len(memory.content.split())
            
            if current_tokens + memory_tokens > max_tokens:
                break
            
            context.append({
                "role": memory.extra_metadata.get("role", "user"),
                "content": memory.content,
                "timestamp": memory.created_at.isoformat(),
            })
            
            current_tokens += memory_tokens
        
        return list(reversed(context))  # Return in chronological order
    
    async def add_conversation_message(
        self,
        task_id: str,
        role: str,
        content: str,
        org_id: str,
        importance: float = 0.5,
    ) -> AgentMemory:
        """Add a conversation message to memory."""
        memory_data = AgentMemoryCreate(
            task_id=task_id,
            memory_type=MemoryTypeEnum.CONVERSATION,
            content=content,
            importance=importance,
            metadata={
                "role": role,
            }
        )
        
        return await self.create_memory(memory_data, org_id)
    
    async def add_tool_output(
        self,
        task_id: str,
        tool_name: str,
        operation: str,
        output: Dict[str, Any],
        org_id: str,
        importance: float = 0.7,
    ) -> AgentMemory:
        """Add tool output to memory."""
        import json
        
        memory_data = AgentMemoryCreate(
            task_id=task_id,
            memory_type=MemoryTypeEnum.TOOL_OUTPUT,
            content=json.dumps(output),
            importance=importance,
            metadata={
                "tool_name": tool_name,
                "operation": operation,
            }
        )
        
        return await self.create_memory(memory_data, org_id)
    
    async def add_reasoning_step(
        self,
        task_id: str,
        reasoning: str,
        step_index: int,
        org_id: str,
        importance: float = 0.8,
    ) -> AgentMemory:
        """Add reasoning step to memory."""
        memory_data = AgentMemoryCreate(
            task_id=task_id,
            memory_type=MemoryTypeEnum.REASONING,
            content=reasoning,
            importance=importance,
            metadata={
                "step_index": step_index,
            }
        )
        
        return await self.create_memory(memory_data, org_id)
    
    async def add_task_context(
        self,
        task_id: str,
        key: str,
        value: Any,
        org_id: str,
        importance: float = 0.6,
    ) -> AgentMemory:
        """Add task context to memory."""
        import json
        
        if isinstance(value, (dict, list)):
            content = json.dumps(value)
        else:
            content = str(value)
        
        memory_data = AgentMemoryCreate(
            task_id=task_id,
            memory_type=MemoryTypeEnum.TASK,
            content=content,
            key=key,
            importance=importance,
        )
        
        return await self.create_memory(memory_data, org_id)
    
    async def get_task_context(
        self,
        task_id: str,
        org_id: str,
    ) -> Dict[str, Any]:
        """Get all task context as a dictionary."""
        memories = await self.get_task_memory(
            task_id, org_id, MemoryTypeEnum.TASK
        )
        
        context = {}
        for memory in memories:
            if memory.key:
                context[memory.key] = memory.content
        
        return context
    
    async def cleanup_expired_memory(self, org_id: str) -> int:
        """Clean up expired memory entries.
        
        Returns:
            Number of deleted entries
        """
        result = await self.db.execute(
            select(AgentMemory).where(
                and_(
                    AgentMemory.org_id == org_id,
                    AgentMemory.expires_at < datetime.utcnow()
                )
            )
        )
        expired_memories = result.scalars().all()
        
        count = 0
        for memory in expired_memories:
            await self.db.delete(memory)
            count += 1
        
        await self.db.commit()
        
        logger.info(f"Cleaned up {count} expired memory entries for org {org_id}")
        return count
    
    async def get_memory_statistics(
        self,
        task_id: str,
        org_id: str,
    ) -> Dict[str, Any]:
        """Get memory usage statistics for a task."""
        memories = await self.get_task_memory(task_id, org_id)
        
        if not memories:
            return {
                "total_entries": 0,
                "by_type": {},
                "total_importance": 0.0,
                "avg_importance": 0.0,
            }
        
        by_type = {}
        total_importance = 0.0
        
        for memory in memories:
            by_type[memory.memory_type] = by_type.get(memory.memory_type, 0) + 1
            total_importance += memory.importance
        
        return {
            "total_entries": len(memories),
            "by_type": by_type,
            "total_importance": total_importance,
            "avg_importance": total_importance / len(memories),
        }
    
    async def summarize_memory(
        self,
        task_id: str,
        org_id: str,
    ) -> Dict[str, Any]:
        """Summarize memory for a task."""
        memories = await self.get_task_memory(task_id, org_id)
        
        summary = {
            "task_id": task_id,
            "total_entries": len(memories),
            "conversation_entries": 0,
            "tool_outputs": 0,
            "reasoning_steps": 0,
            "context_entries": 0,
            "high_importance_count": 0,
            "oldest_entry": None,
            "newest_entry": None,
        }
        
        if not memories:
            return summary
        
        for memory in memories:
            if memory.memory_type == MemoryTypeEnum.CONVERSATION:
                summary["conversation_entries"] += 1
            elif memory.memory_type == MemoryTypeEnum.TOOL_OUTPUT:
                summary["tool_outputs"] += 1
            elif memory.memory_type == MemoryTypeEnum.REASONING:
                summary["reasoning_steps"] += 1
            elif memory.memory_type == MemoryTypeEnum.TASK:
                summary["context_entries"] += 1
            
            if memory.importance > 0.8:
                summary["high_importance_count"] += 1
        
        # Get oldest and newest entries
        sorted_memories = sorted(memories, key=lambda m: m.created_at)
        summary["oldest_entry"] = sorted_memories[0].created_at.isoformat()
        summary["newest_entry"] = sorted_memories[-1].created_at.isoformat()
        
        return summary
    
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
    
    async def export_memory(
        self,
        task_id: str,
        org_id: str,
    ) -> Dict[str, Any]:
        """Export all memory for a task.
        
        Returns:
            Dictionary containing all memory entries organized by type
        """
        memories = await self.get_task_memory(task_id, org_id)
        
        export = {
            "task_id": task_id,
            "exported_at": datetime.utcnow().isoformat(),
            "total_entries": len(memories),
            "memory_by_type": {},
        }
        
        for memory in memories:
            memory_type = memory.memory_type
            if memory_type not in export["memory_by_type"]:
                export["memory_by_type"][memory_type] = []
            
            export["memory_by_type"][memory_type].append({
                "id": str(memory.id),
                "key": memory.key,
                "content": memory.content,
                "importance": memory.importance,
                "metadata": memory.extra_metadata,
                "created_at": memory.created_at.isoformat(),
                "accessed_at": memory.accessed_at.isoformat() if memory.accessed_at else None,
            })
        
        return export
    
    async def import_memory(
        self,
        task_id: str,
        memory_data: Dict[str, Any],
        org_id: str,
    ) -> int:
        """Import memory entries from exported data.
        
        Returns:
            Number of imported entries
        """
        count = 0
        
        for memory_type, memories in memory_data.get("memory_by_type", {}).items():
            for mem_data in memories:
                try:
                    memory = AgentMemory(
                        task_id=task_id,
                        org_id=org_id,
                        memory_type=memory_type,
                        content=mem_data["content"],
                        key=mem_data.get("key"),
                        importance=mem_data.get("importance", 0.5),
                        metadata=mem_data.get("metadata", {}),
                    )
                    self.db.add(memory)
                    count += 1
                except Exception as e:
                    logger.error(f"Failed to import memory entry: {e}")
                    continue
        
        await self.db.commit()
        
        logger.info(f"Imported {count} memory entries for task {task_id}")
        return count