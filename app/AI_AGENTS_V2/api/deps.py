"""
API Dependencies — V2
=====================
Authentication and dependency injection for the API.
Reuses V1 auth where possible.
"""

from typing import Optional, Dict, Any
from fastapi import Request, HTTPException, WebSocket
import jwt
import logging

from app.config.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


async def get_current_user(request: Request) -> Dict[str, Any]:
    """
    Extract and validate user from JWT token.
    Supports both Authorization header and query param.
    """
    # Development mode: auto-auth
    if settings.environment == "development":
        return {"id": "00000000-0000-0000-0000-000000000001", "email": "dev@test.com"}

    # Try Authorization header
    auth_header = request.headers.get("Authorization", "")
    token = None
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]

    # Try query param fallback
    if not token:
        token = request.query_params.get("token")

    if not token:
        raise HTTPException(status_code=401, detail="Missing authentication token")

    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"], audience="authenticated")
        return {
            "id": payload.get("sub", payload.get("user_id")),
            "email": payload.get("email"),
        }
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


async def get_ws_user(websocket: WebSocket) -> Optional[Dict[str, Any]]:
    """Extract user from WebSocket connection params."""
    if settings.environment == "development":
        return {"id": "00000000-0000-0000-0000-000000000001", "email": "dev@test.com"}

    token = websocket.query_params.get("token")
    if not token:
        return None

    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"], audience="authenticated")
        return {
            "id": payload.get("sub", payload.get("user_id")),
            "email": payload.get("email"),
        }
    except jwt.InvalidTokenError as e:
        logger.warning(f"WS JWT decode failed: {type(e).__name__}: {e}")
        return None
