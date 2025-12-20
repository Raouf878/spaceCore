"""
Dashboard API Routes
====================
Endpoints for dashboard data and diagnostics overview.
"""

from fastapi import APIRouter, Depends, HTTPException
from typing import Optional, Dict, Any

from app.AI_AGENTS.api.dependency import get_current_user
from app.AI_AGENTS.models.user import User
from app.AI_AGENTS.services.farm_services import diagnostic_service, farm_service

router = APIRouter()


@router.get("/")
async def get_dashboard(
    farm_id: Optional[str] = None,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Get dashboard overview data.

    Returns field health summary and status counts.
    """
    try:
        data = await diagnostic_service.get_dashboard_data(
            user_id=current_user.id,
            farm_id=farm_id
        )
        return data
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/health-summary")
async def get_health_summary(
    farm_id: Optional[str] = None,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Get quick health summary for all fields.
    """
    try:
        data = await diagnostic_service.get_dashboard_data(
            user_id=current_user.id,
            farm_id=farm_id
        )
        return {
            "summary": data.get("summary", {}),
            "last_updated": data.get("last_updated")
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/diagnose/{farm_id}")
async def run_diagnostics(
    farm_id: str,
    force_refresh: bool = False,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Run full diagnostics for a farm.

    This invokes the AI diagnostic agent to analyze all fields.
    """
    try:
        results = await diagnostic_service.run_diagnostics_for_farm(
            farm_id=farm_id,
            user_id=current_user.id,
            force_refresh=force_refresh
        )
        return {
            "farm_id": farm_id,
            "diagnostics": results,
            "field_count": len(results)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
