"""
Farms API Routes
================
Endpoints for farm and field management via AI Agents module.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, List, Dict, Any

from app.AI_AGENTS.api.dependency import get_current_user
from app.AI_AGENTS.models.user import User
from app.AI_AGENTS.services.farm_services import farm_service

router = APIRouter()


class CreateFarmRequest(BaseModel):
    """Request to create a farm."""
    farm_name: str
    geometry: Optional[dict] = None  # GeoJSON


@router.get("/")
async def list_farms(
    active_only: bool = True,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """List all farms for the current user."""
    try:
        farms = await farm_service.list_farms(
            user_id=current_user.id,
            active_only=active_only
        )
        return {
            "farms": [f.model_dump() for f in farms],
            "count": len(farms)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{farm_id}")
async def get_farm(
    farm_id: str,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Get a specific farm."""
    try:
        farm = await farm_service.get_farm(farm_id)
        if not farm:
            raise HTTPException(status_code=404, detail="Farm not found")
        return farm.model_dump()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{farm_id}/fields")
async def get_farm_fields(
    farm_id: str,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Get all fields for a farm with their current indices."""
    try:
        fields = await farm_service.get_farm_fields(farm_id)
        return {
            "farm_id": farm_id,
            "fields": [f.model_dump() for f in fields],
            "count": len(fields)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{farm_id}/fields/{field_id}")
async def get_field(
    farm_id: str,
    field_id: str,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Get a specific field with its current indices."""
    try:
        field = await farm_service.get_field_with_indices(field_id)
        if not field:
            raise HTTPException(status_code=404, detail="Field not found")
        return field.model_dump()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/")
async def create_farm(
    request: CreateFarmRequest,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Create a new farm."""
    try:
        farm = await farm_service.create_farm(
            user_id=current_user.id,
            farm_name=request.farm_name,
            geometry=request.geometry
        )
        if not farm:
            raise HTTPException(status_code=500, detail="Failed to create farm")
        return {"farm": farm.model_dump(), "message": "Farm created successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
