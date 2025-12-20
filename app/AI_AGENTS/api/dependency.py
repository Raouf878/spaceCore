"""
API Dependencies
================
Shared dependencies for API routes including authentication.
"""

from typing import Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt

from app.config.config import get_settings
from app.AI_AGENTS.models.user import User
from app.AI_AGENTS.services import farm_service

settings = get_settings()
security = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)
) -> User:
    """
    Get the current authenticated user from JWT token.
    
    For development, returns a mock user if no token provided.
    """
    # Development mode: return mock user
    if settings.environment == "development" and not credentials:
        return User(
            id="dev-user-1",
            email="dev@example.com",
            name="Development User",
            default_farm_id="farm-1"
        )
    
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.secret_key,
            algorithms=["HS256"]
        )
        user_id: str = payload.get("sub")
        
        if user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token"
            )
        
        user = await user_service.get_user(user_id)
        
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found"
            )
        
        return user
        
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials"
        )


async def get_current_user_ws(token: Optional[str]) -> Optional[User]:
    """
    Get user from token for WebSocket connections.
    
    Returns None if authentication fails (doesn't raise).
    """
    if settings.environment == "development" and not token:
        return User(
            id="dev-user-1",
            email="dev@example.com",
            name="Development User",
            default_farm_id="farm-1"
        )
    
    if not token:
        return None
    
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
        user_id: str = payload.get("sub")
        
        if user_id is None:
            return None
        
        user = await user_service.get_user(user_id)
        return user
        
    except JWTError:
        return None
