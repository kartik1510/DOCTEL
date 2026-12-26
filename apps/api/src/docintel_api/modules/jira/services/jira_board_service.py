"""
Jira Board Service - Board discovery and management

Service for discovering and managing Jira boards (Scrum and Kanban).
"""

from typing import Optional, List, Dict, Any
from datetime import datetime
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import select

from docintel_api.modules.jira.models import JiraWorkspace, JiraBoard, JiraBoardType
from docintel_api.modules.jira.services.jira_api_service import JiraAPIService


class JiraBoardService:
    """Service for Jira board operations"""
    
    def __init__(self, db: Session, workspace_id: UUID):
        self.db = db
        self.workspace_id = workspace_id
        self.workspace = self._get_workspace()
    
    def _get_workspace(self) -> JiraWorkspace:
        """Get workspace record"""
        workspace = self.db.get(JiraWorkspace, self.workspace_id)
        if not workspace:
            raise ValueError("Workspace not found")
        return workspace
    
    async def discover_boards(
        self,
        project_key: Optional[str] = None,
        board_type: Optional[str] = None
    ) -> List[JiraBoard]:
        """
        Discover all accessible boards
        
        Args:
            project_key: Filter by project key
            board_type: Filter by board type (scrum/kanban)
            
        Returns:
            List of discovered boards
        """
        api_service = JiraAPIService(self.db, self.workspace_id)
        boards = []
        start_at = 0
        batch_size = 50
        
        try:
            while True:
                result = await api_service.get_boards(
                    project_key=project_key,
                    board_type=board_type,
                    start_at=start_at,
                    max_results=batch_size
                )
                
                board_values = result.get("values", [])
                if not board_values:
                    break
                
                for board_data in board_values:
                    board = await self._sync_board_data(board_data)
                    if board:
                        boards.append(board)
                
                self.db.commit()
                
                if len(board_values) < batch_size:
                    break
                
                start_at += batch_size
                
        finally:
            await api_service.close()
        
        return boards
    
    async def discover_boards_for_project(self, project_key: str) -> List[JiraBoard]:
        """
        Discover boards for a specific project
        
        Args:
            project_key: Project key
            
        Returns:
            List of discovered boards
        """
        return await self.discover_boards(project_key=project_key)
    
    async def _sync_board_data(self, board_data: Dict[str, Any]) -> Optional[JiraBoard]:
        """
        Sync board data from API
        
        Args:
            board_data: Board data from Jira API
            
        Returns:
            Created or updated board
        """
        # Get project if available
        project_id = None
        if "location" in board_data and "projectKey" in board_data["location"]:
            project = self.db.execute(
                select(JiraBoard).where(
                    JiraBoard.workspace_id == self.workspace_id
                )
            ).first()
            # We'll handle project mapping separately
        
        # Determine board type
        board_type_str = board_data.get("type", "").lower()
        board_type = None
        if board_type_str == "scrum":
            board_type = JiraBoardType.SCRUM
        elif board_type_str == "kanban":
            board_type = JiraBoardType.KANBAN
        
        # Check if board exists
        existing_board = self.db.execute(
            select(JiraBoard).where(
                JiraBoard.workspace_id == self.workspace_id,
                JiraBoard.board_id == str(board_data.get("id"))
            )
        ).scalar_one_or_none()
        
        board_data_dict = {
            "org_id": self.workspace.org_id,
            "workspace_id": self.workspace_id,
            "board_id": str(board_data.get("id")),
            "board_name": board_data.get("name"),
            "board_type": board_type,
            "url": board_data.get("self"),
            "description": board_data.get("description", ""),
            "column_config": self._extract_column_config(board_data),
            "filter_config": {
                "query": board_data.get("filter", {}).get("query", ""),
                "filter_id": board_data.get("filter", {}).get("id")
            }
        }
        
        if existing_board:
            # Update existing board
            for key, value in board_data_dict.items():
                if key != "board_id" and hasattr(existing_board, key):
                    setattr(existing_board, key, value)
            
            existing_board.updated_at = datetime.utcnow()
            board = existing_board
        else:
            # Create new board
            board = JiraBoard(**board_data_dict)
            self.db.add(board)
        
        return board
    
    def _extract_column_config(self, board_data: Dict[str, Any]) -> Dict[str, Any]:
        """Extract column configuration from board data"""
        column_config = {
            "columns": [],
            "mapping": {}
        }
        
        # Column config is usually in a separate API call
        # This is a placeholder for the structure
        if "columnConfig" in board_data:
            column_config["columns"] = board_data["columnConfig"].get("columns", [])
        
        return column_config
    
    async def get_board_details(self, board_id: str) -> Optional[Dict[str, Any]]:
        """
        Get detailed board information from Jira API
        
        Args:
            board_id: Board ID
            
        Returns:
            Board details
        """
        api_service = JiraAPIService(self.db, self.workspace_id)
        
        try:
            board_data = await api_service.get_board(board_id)
            return board_data
        finally:
            await api_service.close()
    
    async def get_board_issues(
        self,
        board_id: str,
        start_at: int = 0,
        max_results: int = 50
    ) -> List[Dict[str, Any]]:
        """
        Get issues for a board
        
        Args:
            board_id: Board ID
            start_at: Pagination start
            max_results: Maximum results
            
        Returns:
            List of issues
        """
        api_service = JiraAPIService(self.db, self.workspace_id)
        
        try:
            result = await api_service.get_board_issues(board_id, start_at, max_results)
            return result.get("issues", [])
        finally:
            await api_service.close()
    
    def get_local_board(self, board_id: UUID) -> Optional[JiraBoard]:
        """
        Get local board record
        
        Args:
            board_id: Local board ID
            
        Returns:
            Board record
        """
        return self.db.get(JiraBoard, board_id)
    
    def list_boards(
        self,
        board_type: Optional[JiraBoardType] = None,
        is_selected: Optional[bool] = None,
        limit: int = 100
    ) -> List[JiraBoard]:
        """
        List boards with optional filtering
        
        Args:
            board_type: Filter by board type
            is_selected: Filter by selection status
            limit: Maximum results
            
        Returns:
            List of boards
        """
        query = select(JiraBoard).where(
            JiraBoard.workspace_id == self.workspace_id
        )
        
        if board_type is not None:
            query = query.where(JiraBoard.board_type == board_type)
        
        if is_selected is not None:
            query = query.where(JiraBoard.is_selected == is_selected)
        
        return self.db.execute(
            query.order_by(JiraBoard.board_name).limit(limit)
        ).scalars().all()
    
    def select_boards(self, board_ids: List[UUID]) -> int:
        """
        Select boards for synchronization
        
        Args:
            board_ids: List of board IDs to select
            
        Returns:
            Number of boards selected
        """
        count = 0
        for board_id in board_ids:
            board = self.db.get(JiraBoard, board_id)
            if board and board.workspace_id == self.workspace_id:
                board.is_selected = True
                count += 1
        
        self.db.commit()
        return count
    
    def deselect_boards(self, board_ids: List[UUID]) -> int:
        """
        Deselect boards from synchronization
        
        Args:
            board_ids: List of board IDs to deselect
            
        Returns:
            Number of boards deselected
        """
        count = 0
        for board_id in board_ids:
            board = self.db.get(JiraBoard, board_id)
            if board and board.workspace_id == self.workspace_id:
                board.is_selected = False
                count += 1
        
        self.db.commit()
        return count


# Convenience functions
async def discover_boards(db: Session, workspace_id: UUID) -> List[JiraBoard]:
    """Discover boards for workspace"""
    service = JiraBoardService(db, workspace_id)
    return await service.discover_boards()


async def get_board_details(db: Session, workspace_id: UUID, board_id: str) -> Optional[Dict[str, Any]]:
    """Get board details"""
    service = JiraBoardService(db, workspace_id)
    return await service.get_board_details(board_id)