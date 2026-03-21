"""
Farm Service — V2
==================
Farm-level operations. In our system, farm = field (no separate field concept).
Also provides farmer profile loading for session initialization.
"""

from typing import Optional, Dict, Any
import logging

from app.AI_AGENTS_V2.services.farm_services import farm_service

logger = logging.getLogger(__name__)


async def get_farm(farm_id: str) -> Optional[Dict[str, Any]]:
    """Get farm data as a dict for the agent."""
    farm = await farm_service.get_farm(farm_id)
    if not farm:
        return None
    return {
        "id": farm.id,
        "name": farm.farm_name,
        "crop_type": farm.crop_type,
        "region_id": farm.region_id,
        "area_hectares": farm.area_hectares,
        "latitude": farm.center_lat,
        "longitude": farm.center_lng,
    }


async def get_farm_indices(farm_id: str) -> Optional[Dict[str, Any]]:
    """
    Get current vegetation indices for a farm.
    Farm = field in our system, so this returns the farm's own indices.
    """
    fields = await farm_service.get_farm_fields(farm_id)
    if not fields:
        return None

    f = fields[0]  # farm is the field

    # Build index observations
    index_observations = {}
    if f.current_indices:
        indices_dict = f.current_indices.model_dump()
        for idx_name, value in indices_dict.items():
            if idx_name == "observation_date" or value is None:
                continue

            previous_value = None
            if f.previous_indices:
                previous_value = getattr(f.previous_indices, idx_name, None)

            days_since = f.days_since_previous
            if hasattr(days_since, "days"):
                days_since = days_since.days
            elif days_since is None:
                days_since = 5

            index_observations[idx_name] = {
                "value": value,
                "previous_value": previous_value,
                "days_since_previous": days_since,
            }

    return {
        "farm_id": farm_id,
        "farm_name": f.name,
        "crop_id": f.crop_id,
        "growth_stage": f.current_growth_stage,
        "region_id": f.region_id,
        "area_hectares": f.area_hectares,
        "index_observations": index_observations,
        "observation_date": (
            f.current_indices.observation_date.isoformat()
            if f.current_indices and f.current_indices.observation_date
            else None
        ),
    }


async def load_farmer_profile(farm_id: str) -> Optional[Dict[str, Any]]:
    """
    Load the farmer's profile for system prompt injection.

    This is called BEFORE the agent starts thinking, so it already knows:
    - Farm location (lat/lon)
    - Crop type
    - Region
    - Area
    - Current growth stage (if available)
    - Latest index observation date

    The agent won't need to call get_farm_data tool if this is loaded.
    """
    farm_data = await get_farm(farm_id)
    if not farm_data:
        return None

    # Also get current indices metadata (not full values — just context)
    indices_data = await get_farm_indices(farm_id)

    profile = {
        "farm_id": farm_id,
        "farm_name": farm_data.get("name", "Unknown"),
        "crop_type": farm_data.get("crop_type"),
        "region_id": farm_data.get("region_id"),
        "area_hectares": farm_data.get("area_hectares"),
        "latitude": farm_data.get("latitude"),
        "longitude": farm_data.get("longitude"),
    }

    if indices_data:
        profile["growth_stage"] = indices_data.get("growth_stage")
        profile["last_observation_date"] = indices_data.get("observation_date")
        profile["indices_available"] = list(indices_data.get("index_observations", {}).keys())

    return profile
