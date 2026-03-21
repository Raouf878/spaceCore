"""
Farm Service — V2
==================
Farm-level operations. In our system, farm = field (no separate field concept).
Also provides farmer profile loading for session initialization.
"""

from typing import List, Optional, Dict, Any, Union
from datetime import date, datetime
from pydantic import BaseModel, Field, field_validator
import logging

from app.database.database import supabase

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# PYDANTIC MODELS
# ═══════════════════════════════════════════════════════════════════════════════

class Location(BaseModel):
    """Geographic location."""
    latitude: float
    longitude: float


class Farm(BaseModel):
    """Farm entity."""
    id: str
    farm_name: str
    user_id: Optional[str] = None
    area_hectares: Optional[float] = None
    location: Optional[Location] = None
    bbox: Optional[List[float]] = None  # [min_lon, min_lat, max_lon, max_lat]
    center_lat: Optional[float] = None
    center_lng: Optional[float] = None
    sentinel_tile: Optional[str] = None
    is_active: bool = True
    created_at: Optional[datetime] = None
    crop_type: Optional[str] = None
    region_id: Optional[str] = None


class FieldIndices(BaseModel):
    """Current vegetation indices for a field."""
    ndvi: Optional[float] = None
    evi: Optional[float] = None
    savi: Optional[float] = None
    ndre: Optional[float] = None
    ndwi: Optional[float] = None
    gndvi: Optional[float] = None
    msavi: Optional[float] = None
    arvi: Optional[float] = None
    cig: Optional[float] = None
    cire: Optional[float] = None
    ndmi: Optional[float] = None
    lai: Optional[float] = None
    observation_date: Optional[date] = None

    @field_validator('observation_date', mode='before')
    @classmethod
    def parse_date(cls, v):
        if v is None:
            return None
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            try:
                return datetime.strptime(v, '%Y-%m-%d').date()
            except ValueError:
                return None
        return None


class FieldData(BaseModel):
    """Field with current indices and metadata."""
    id: str
    name: str
    farm_id: str
    crop_id: Optional[str] = None
    current_growth_stage: Optional[str] = None
    region_id: Optional[str] = None
    area_hectares: Optional[float] = None
    planted_date: Optional[Union[date, str]] = None
    current_indices: Optional[FieldIndices] = None
    previous_indices: Optional[FieldIndices] = None
    days_since_previous: Optional[int] = None

    @field_validator('planted_date', mode='before')
    @classmethod
    def parse_planted_date(cls, v):
        if v is None:
            return None
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            try:
                return datetime.strptime(v, '%Y-%m-%d').date()
            except ValueError:
                return v
        return v

    @field_validator('days_since_previous', mode='before')
    @classmethod
    def parse_days_since_previous(cls, v):
        """Ensure days_since_previous is an integer, not a timedelta."""
        if v is None:
            return None
        if isinstance(v, int):
            return v
        if hasattr(v, 'days'):
            return v.days
        try:
            return int(v)
        except (ValueError, TypeError):
            return None


# ═══════════════════════════════════════════════════════════════════════════════
# FARM SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class FarmService:
    """Service for farm and field operations."""

    async def get_farm(self, farm_id: str) -> Optional[Farm]:
        """Get farm by ID."""
        try:
            result = supabase.table('farm_boundaries')\
                .select('*')\
                .eq('id', farm_id)\
                .maybe_single()\
                .execute()

            if result and result.data:
                data = result.data
                location = None
                if data.get('center_lat') and data.get('center_lng'):
                    location = Location(
                        latitude=data['center_lat'],
                        longitude=data['center_lng']
                    )

                return Farm(
                    id=data['id'],
                    farm_name=data.get('farm_name', ''),
                    user_id=data.get('user_id'),
                    area_hectares=data.get('area_hectares'),
                    location=location,
                    bbox=data.get('bbox'),
                    center_lat=data.get('center_lat'),
                    center_lng=data.get('center_lng'),
                    sentinel_tile=data.get('sentinel_tile'),
                    is_active=data.get('is_active', True),
                    created_at=data.get('created_at'),
                    crop_type=data.get('crop_type'),
                    region_id=data.get('region_id')
                )
            return None
        except Exception as e:
            logger.error(f"Error getting farm {farm_id}: {e}")
            return None

    async def get_farm_fields(self, farm_id: str) -> List[FieldData]:
        """
        Get all fields for a farm.

        Note: Currently treats each farm as a single field since the database
        doesn't have a separate fields table. The farm itself is returned as a field.
        """
        try:
            farm = await self.get_farm(farm_id)
            if not farm:
                print(f"Farm {farm_id} not found")
                return []

            indices_result = supabase.table('vegetation_indices')\
                .select('*')\
                .eq('farm_id', farm_id)\
                .order('date', desc=True)\
                .limit(2)\
                .execute()

            current_indices = None
            previous_indices = None
            days_since_previous = None

            if indices_result.data:
                current = indices_result.data[0]
                current_indices = FieldIndices(
                    ndvi=current.get('ndvi_mean'),
                    evi=current.get('evi_mean'),
                    savi=current.get('savi_mean'),
                    ndre=current.get('ndre_mean'),
                    ndwi=current.get('ndwi_mean'),
                    gndvi=current.get('gndvi_mean'),
                    lai=current.get('lai_estimate'),
                    observation_date=current.get('date')
                )

                if len(indices_result.data) > 1:
                    prev = indices_result.data[1]
                    previous_indices = FieldIndices(
                        ndvi=prev.get('ndvi_mean'),
                        evi=prev.get('evi_mean'),
                        savi=prev.get('savi_mean'),
                        ndre=prev.get('ndre_mean'),
                        ndwi=prev.get('ndwi_mean'),
                        gndvi=prev.get('gndvi_mean'),
                        lai=prev.get('lai_estimate'),
                        observation_date=prev.get('date')
                    )

                    if current.get('date') and prev.get('date'):
                        try:
                            current_date = datetime.strptime(current['date'], '%Y-%m-%d').date()
                            prev_date = datetime.strptime(prev['date'], '%Y-%m-%d').date()
                            days_since_previous = (current_date - prev_date).days
                        except Exception:
                            days_since_previous = 5

            return [FieldData(
                id=farm.id,
                name=farm.farm_name,
                farm_id=farm.id,
                crop_id=farm.crop_type,
                current_growth_stage=None,
                region_id=farm.region_id,
                area_hectares=farm.area_hectares,
                current_indices=current_indices,
                previous_indices=previous_indices,
                days_since_previous=days_since_previous
            )]

        except Exception as e:
            logger.error(f"Error getting fields for farm {farm_id}: {e}")
            return []

    async def get_field_with_indices(self, field_id: str) -> Optional[FieldData]:
        """Get field with current vegetation indices."""
        try:
            fields = await self.get_farm_fields(field_id)
            return fields[0] if fields else None
        except Exception as e:
            logger.error(f"Error getting field {field_id}: {e}")
            return None

    async def list_farms(self, user_id: str, active_only: bool = True) -> List[Farm]:
        """List farms for user."""
        try:
            query = supabase.table('farm_boundaries').select('*')

            if active_only:
                query = query.eq('is_active', True)

            result = query.execute()

            farms = []
            for data in result.data:
                location = None
                if data.get('center_lat') and data.get('center_lng'):
                    location = Location(
                        latitude=data['center_lat'],
                        longitude=data['center_lng']
                    )

                farms.append(Farm(
                    id=data['id'],
                    farm_name=data.get('farm_name', ''),
                    user_id=data.get('user_id'),
                    area_hectares=data.get('area_hectares'),
                    location=location,
                    bbox=data.get('bbox'),
                    center_lat=data.get('center_lat'),
                    center_lng=data.get('center_lng'),
                    sentinel_tile=data.get('sentinel_tile'),
                    is_active=data.get('is_active', True),
                    created_at=data.get('created_at')
                ))

            return farms
        except Exception as e:
            logger.error(f"Error listing farms: {e}")
            return []

    async def create_farm(self, user_id: str, **kwargs) -> Optional[Farm]:
        """Create a farm."""
        try:
            import json

            farm_data = {
                'farm_name': kwargs.get('farm_name', 'New Farm'),
                'user_id': user_id,
                'is_active': True
            }

            if 'geometry' in kwargs:
                result = supabase.rpc('insert_farm', {
                    'farm_name': farm_data['farm_name'],
                    'geojson': json.dumps(kwargs['geometry'])
                }).execute()
            else:
                result = supabase.table('farm_boundaries')\
                    .insert(farm_data)\
                    .execute()

            if result.data:
                return await self.get_farm(result.data[0]['id'])
            return None
        except Exception as e:
            logger.error(f"Error creating farm: {e}")
            return None

    async def create_field(self, farm_id: str, **kwargs) -> Optional[FieldData]:
        """
        Create a field within a farm.

        Note: Currently not implemented as the database treats farms as fields.
        """
        logger.warning("create_field not implemented - farms are treated as fields")
        return None


farm_service = FarmService()


# ═══════════════════════════════════════════════════════════════════════════════
# AGENT-FACING HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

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
