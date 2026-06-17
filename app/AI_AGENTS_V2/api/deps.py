"""
API Dependencies — V2
=====================
Authentication and dependency injection for the API.
Reuses V1 auth where possible.
"""

from typing import Optional, Dict, Any
from fastapi import Request, HTTPException, WebSocket
import jwt
from jwt import PyJWKClient
import logging

from app.config.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# Supabase signs JWTs with asymmetric keys (ES256/RS256) on newer projects and
# with a shared HS256 secret on legacy projects. Resolve the public signing key
# from the project's JWKS endpoint for asymmetric tokens; fall back to the
# shared secret for HS256. The JWKS client caches keys internally.
_jwks_client = PyJWKClient(f"{settings.supabase_url}/auth/v1/.well-known/jwks.json")


def _decode_supabase_jwt(token: str) -> Dict[str, Any]:
    """Verify a Supabase access token regardless of signing algorithm."""
    alg = jwt.get_unverified_header(token).get("alg", "HS256")
    if alg == "HS256":
        key = settings.secret_key
    else:
        key = _jwks_client.get_signing_key_from_jwt(token).key
    return jwt.decode(token, key, algorithms=[alg], audience="authenticated")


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
        payload = _decode_supabase_jwt(token)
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
        payload = _decode_supabase_jwt(token)
        return {
            "id": payload.get("sub", payload.get("user_id")),
            "email": payload.get("email"),
        }
    except jwt.InvalidTokenError as e:
        logger.warning(f"WS JWT decode failed: {type(e).__name__}: {e}")
        return None
