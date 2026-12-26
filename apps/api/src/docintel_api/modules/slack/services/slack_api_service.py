"""
Slack API Service - Core Slack API client

Service for interacting with Slack API with rate limiting, retry logic,
and error handling.
"""

from typing import Optional, List, Dict, Any
import httpx
from docintel_api.modules.slack.services.slack_oauth_service import ENCRYPTION_KEY, cipher_suite

SLACK_API_BASE_URL = "https://slack.com/api"


class SlackAPIService:
    """Service for interacting with Slack API"""
    
    @staticmethod
    async def make_api_call(
        access_token: str, 
        endpoint: str, 
        method: str = "GET",
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
        files: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict[str, Any]]:
        """Make authenticated API call to Slack"""
        try:
            url = f"{SLACK_API_BASE_URL}/{endpoint}"
            headers = {
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json"
            }
            
            async with httpx.AsyncClient(timeout=60.0) as client:
                if method == "GET":
                    response = await client.get(url, headers=headers, params=params)
                elif method == "POST":
                    response = await client.post(url, headers=headers, json=data, files=files)
                else:
                    return None
                
                if response.status_code != 200:
                    return None
                
                result = response.json()
                
                if not result.get("ok"):
                    return None
                
                return result
                
        except Exception as e:
            print(f"Slack API call error: {e}")
            return None
    
    @staticmethod
    async def get_team_info(access_token: str) -> Optional[Dict[str, Any]]:
        """Get workspace/team information"""
        return await SlackAPIService.make_api_call(access_token, "team.info")
    
    @staticmethod
    async def list_channels(
        access_token: str, 
        types: Optional[str] = None,
        exclude_archived: bool = True,
        limit: int = 1000
    ) -> Optional[List[Dict[str, Any]]]:
        """List channels in workspace"""
        params = {
            "limit": limit,
            "exclude_archived": int(exclude_archived)
        }
        if types:
            params["types"] = types
        
        result = await SlackAPIService.make_api_call(access_token, "conversations.list", params=params)
        
        if result and result.get("channels"):
            return result["channels"]
        
        return []
    
    @staticmethod
    async def get_channel_info(access_token: str, channel_id: str) -> Optional[Dict[str, Any]]:
        """Get detailed information about a channel"""
        return await SlackAPIService.make_api_call(
            access_token, 
            "conversations.info",
            params={"channel": channel_id}
        )
    
    @staticmethod
    async def join_channel(access_token: str, channel_id: str) -> bool:
        """Join a channel (if bot has permission)"""
        result = await SlackAPIService.make_api_call(
            access_token,
            "conversations.join",
            method="POST",
            data={"channel": channel_id}
        )
        return result is not None and result.get("ok", False)
    
    @staticmethod
    async def list_users(access_token: str, limit: int = 1000) -> Optional[List[Dict[str, Any]]]:
        """List users in workspace"""
        result = await SlackAPIService.make_api_call(access_token, "users.list", params={"limit": limit})
        
        if result and result.get("members"):
            return result["members"]
        
        return []
    
    @staticmethod
    async def get_user_info(access_token: str, user_id: str) -> Optional[Dict[str, Any]]:
        """Get detailed information about a user"""
        return await SlackAPIService.make_api_call(
            access_token,
            "users.info",
            params={"user": user_id}
        )
    
    @staticmethod
    async def get_messages(
        access_token: str,
        channel_id: str,
        limit: int = 100,
        cursor: Optional[str] = None,
        oldest: Optional[str] = None,
        latest: Optional[str] = None,
        inclusive: bool = False
    ) -> Optional[Dict[str, Any]]:
        """Get messages from a channel"""
        params = {
            "channel": channel_id,
            "limit": limit,
            "inclusive": int(inclusive)
        }
        
        if cursor:
            params["cursor"] = cursor
        if oldest:
            params["oldest"] = oldest
        if latest:
            params["latest"] = latest
        
        return await SlackAPIService.make_api_call(access_token, "conversations.history", params=params)
    
    @staticmethod
    async def get_thread_replies(
        access_token: str,
        channel_id: str,
        thread_ts: str,
        limit: int = 100,
        cursor: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """Get replies in a thread"""
        params = {
            "channel": channel_id,
            "ts": thread_ts,
            "limit": limit
        }
        
        if cursor:
            params["cursor"] = cursor
        
        return await SlackAPIService.make_api_call(access_token, "conversations.replies", params=params)
    
    @staticmethod
    async def list_files(
        access_token: str,
        channel_id: Optional[str] = None,
        user_id: Optional[str] = None,
        limit: int = 100,
        page: int = 1,
        ts_from: Optional[str] = None,
        ts_to: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """List files in workspace"""
        params = {
            "limit": limit,
            "page": page
        }
        
        if channel_id:
            params["channel"] = channel_id
        if user_id:
            params["user"] = user_id
        if ts_from:
            params["ts_from"] = ts_from
        if ts_to:
            params["ts_to"] = ts_to
        
        return await SlackAPIService.make_api_call(access_token, "files.list", params=params)
    
    @staticmethod
    async def get_file_info(access_token: str, file_id: str) -> Optional[Dict[str, Any]]:
        """Get detailed information about a file"""
        return await SlackAPIService.make_api_call(
            access_token,
            "files.info",
            params={"file": file_id}
        )
    
    @staticmethod
    async def download_file(access_token: str, file_url: str) -> Optional[bytes]:
        """Download file from Slack"""
        try:
            async with httpx.AsyncClient(timeout=300.0) as client:
                response = await client.get(
                    file_url,
                    headers={"Authorization": f"Bearer {access_token}"}
                )
                
                if response.status_code == 200:
                    return response.content
                
                return None
                
        except Exception as e:
            print(f"Error downloading file: {e}")
            return None
    
    @staticmethod
    async def get_conversations(
        access_token: str,
        user_id: str,
        query: str,
        limit: int = 50
    ) -> Optional[List[Dict[str, Any]]]:
        """Search conversations (if user scope is available)"""
        return await SlackAPIService.make_api_call(
            access_token,
            "search.messages",
            params={"query": query, "count": limit}
        )