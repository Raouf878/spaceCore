"""
Farm Services
=============
Service layer for farm, field, task, and user operations.
Uses Supabase as the database backend.
"""

from typing import List, Optional, Dict, Any, Union
from datetime import date, datetime, timedelta
from pydantic import BaseModel, Field, field_validator
import uuid
import logging

from app.database.database import supabase
from app.AI_AGENTS.agents.orchestrator.state import (
    ProposedTask,
    TaskStatus,
    TaskPriority,
    TaskCategory
)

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
        # If it's a timedelta, extract the days
        if hasattr(v, 'days'):
            return v.days
        # Try to convert to int
        try:
            return int(v)
        except (ValueError, TypeError):
            return None


class Task(BaseModel):
    """Persisted task entity."""
    id: str
    user_id: str
    farm_id: Optional[str] = None
    field_id: Optional[str] = None
    field_name: Optional[str] = None
    category: str
    title: str
    description: Optional[str] = None
    detailed_instructions: Optional[str] = None
    scheduled_date: date
    time_window: Optional[str] = None
    estimated_duration_minutes: Optional[int] = None
    priority: str
    status: str = "pending"
    triggered_by_condition: Optional[str] = None
    triggered_by_diagnosis_confidence: Optional[float] = None
    resources_needed: List[str] = []
    estimated_cost: Optional[float] = None
    rationale: Optional[str] = None
    expected_outcome: Optional[str] = None
    completed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    session_id: Optional[str] = None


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
            # Get farm data
            farm = await self.get_farm(farm_id)
            if not farm:
                print(f"Farm {farm_id} not found")
                return []

            # Get latest indices for this farm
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

                    # Calculate days between observations
                    if current.get('date') and prev.get('date'):
                        try:
                            current_date = datetime.strptime(current['date'], '%Y-%m-%d').date()
                            prev_date = datetime.strptime(prev['date'], '%Y-%m-%d').date()
                            days_since_previous = (current_date - prev_date).days
                        except:
                            days_since_previous = 5  # Default

            # Return farm as a single field
            return [FieldData(
                id=farm.id,
                name=farm.farm_name,
                farm_id=farm.id,
                crop_id=farm.crop_type,
                current_growth_stage=None,  # Would need crop calendar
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
            # For now, field_id is same as farm_id
            fields = await self.get_farm_fields(field_id)
            return fields[0] if fields else None
        except Exception as e:
            logger.error(f"Error getting field {field_id}: {e}")
            return None

    async def list_farms(self, user_id: str, active_only: bool = True) -> List[Farm]:
        """List farms for user."""
        try:
            query = supabase.table('farm_boundaries')\
                .select('*')

            # If user_id column exists, filter by it
            # For now, return all farms since user_id may not be in the table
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

            # If geometry provided, use RPC to insert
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
        This would require a separate fields table.
        """
        logger.warning("create_field not implemented - farms are treated as fields")
        return None


farm_service = FarmService()


# ═══════════════════════════════════════════════════════════════════════════════
# TASK SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class TaskService:
    """Service for task operations."""

    def _ensure_tasks_table_exists(self):
        """
        Check if tasks table exists, log warning if not.
        The table should be created via Supabase migrations.
        """
        # This is a no-op check - Supabase will error if table doesn't exist
        pass

    async def get_tasks_for_period(
        self,
        user_id: str,
        farm_id: str = None,
        days_ahead: int = 7
    ) -> List[Task]:
        """Get tasks for a time period."""
        try:
            start_date = date.today()
            end_date = start_date + timedelta(days=days_ahead)

            query = supabase.table('tasks')\
                .select('*')\
                .eq('user_id', user_id)\
                .gte('scheduled_date', start_date.isoformat())\
                .lte('scheduled_date', end_date.isoformat())

            if farm_id:
                query = query.eq('farm_id', farm_id)

            result = query.order('scheduled_date').execute()

            return [self._to_task(data) for data in result.data]
        except Exception as e:
            # Table might not exist yet
            if 'relation "tasks" does not exist' in str(e):
                logger.warning("Tasks table does not exist. Run migrations to create it.")
                return []
            logger.error(f"Error getting tasks: {e}")
            return []

    async def list_tasks(
        self,
        user_id: str,
        farm_id: str = None,
        status: str = None,
        category: str = None,
        limit: int = 50
    ) -> List[Task]:
        """List tasks with filters."""
        try:
            query = supabase.table('tasks')\
                .select('*')\
                .eq('user_id', user_id)

            if farm_id:
                query = query.eq('farm_id', farm_id)
            if status:
                query = query.eq('status', status)
            if category:
                query = query.eq('category', category)

            result = query.order('scheduled_date', desc=True).limit(limit).execute()

            return [self._to_task(data) for data in result.data]
        except Exception as e:
            if 'relation "tasks" does not exist' in str(e):
                return []
            logger.error(f"Error listing tasks: {e}")
            return []

    async def get_task(self, task_id: str, user_id: str) -> Optional[Task]:
        """Get a task."""
        try:
            result = supabase.table('tasks')\
                .select('*')\
                .eq('id', task_id)\
                .eq('user_id', user_id)\
                .single()\
                .execute()

            return self._to_task(result.data) if result.data else None
        except Exception as e:
            logger.error(f"Error getting task {task_id}: {e}")
            return None

    async def create_task(self, user_id: str, **kwargs) -> Optional[Task]:
        """Create a task."""
        try:
            task_data = {
                'id': kwargs.get('id', str(uuid.uuid4())),
                'user_id': user_id,
                'farm_id': kwargs.get('farm_id'),
                'field_id': kwargs.get('field_id'),
                'field_name': kwargs.get('field_name'),
                'category': kwargs.get('category', 'other'),
                'title': kwargs.get('title', 'Untitled Task'),
                'description': kwargs.get('description'),
                'detailed_instructions': kwargs.get('detailed_instructions'),
                'scheduled_date': kwargs.get('scheduled_date', date.today().isoformat()),
                'time_window': kwargs.get('time_window'),
                'estimated_duration_minutes': kwargs.get('estimated_duration_minutes'),
                'priority': kwargs.get('priority', 'medium'),
                'status': kwargs.get('status', 'pending'),
                'triggered_by_condition': kwargs.get('triggered_by_condition'),
                'triggered_by_diagnosis_confidence': kwargs.get('triggered_by_diagnosis_confidence'),
                'resources_needed': kwargs.get('resources_needed', []),
                'estimated_cost': kwargs.get('estimated_cost'),
                'rationale': kwargs.get('rationale'),
                'expected_outcome': kwargs.get('expected_outcome'),
                'session_id': kwargs.get('session_id'),
                'created_at': datetime.now().isoformat()
            }

            # Handle date objects
            if isinstance(task_data['scheduled_date'], date):
                task_data['scheduled_date'] = task_data['scheduled_date'].isoformat()

            result = supabase.table('tasks').insert(task_data).execute()

            return self._to_task(result.data[0]) if result.data else None
        except Exception as e:
            logger.error(f"Error creating task: {e}")
            return None

    async def create_task_from_proposed(self, proposed_task: ProposedTask) -> Optional[Task]:
        """Create task from proposed task."""
        try:
            # Extract values handling both object attributes and dict access
            if hasattr(proposed_task, 'model_dump'):
                task_dict = proposed_task.model_dump()
            elif isinstance(proposed_task, dict):
                task_dict = proposed_task
            else:
                task_dict = {
                    'id': getattr(proposed_task, 'id', str(uuid.uuid4())),
                    'field_id': getattr(proposed_task, 'field_id', None),
                    'field_name': getattr(proposed_task, 'field_name', None),
                    'category': getattr(proposed_task, 'category', TaskCategory.OTHER),
                    'title': getattr(proposed_task, 'title', 'Task'),
                    'description': getattr(proposed_task, 'description', ''),
                    'detailed_instructions': getattr(proposed_task, 'detailed_instructions', ''),
                    'scheduled_date': getattr(proposed_task, 'scheduled_date', date.today()),
                    'time_window': getattr(proposed_task, 'time_window', None),
                    'estimated_duration_minutes': getattr(proposed_task, 'estimated_duration_minutes', None),
                    'priority': getattr(proposed_task, 'priority', TaskPriority.MEDIUM),
                    'triggered_by_condition': getattr(proposed_task, 'triggered_by_condition', None),
                    'triggered_by_diagnosis_confidence': getattr(proposed_task, 'triggered_by_diagnosis_confidence', None),
                    'resources_needed': getattr(proposed_task, 'resources_needed', []),
                    'estimated_cost': getattr(proposed_task, 'estimated_cost', None),
                    'rationale': getattr(proposed_task, 'rationale', ''),
                    'expected_outcome': getattr(proposed_task, 'expected_outcome', '')
                }

            # Convert enums to values
            category = task_dict.get('category')
            if hasattr(category, 'value'):
                category = category.value

            priority = task_dict.get('priority')
            if hasattr(priority, 'value'):
                priority = priority.value

            scheduled_date = task_dict.get('scheduled_date')
            if isinstance(scheduled_date, date):
                scheduled_date = scheduled_date.isoformat()

            task_data = {
                'id': task_dict.get('id', str(uuid.uuid4())),
                'user_id': task_dict.get('user_id', 'system'),
                'farm_id': task_dict.get('farm_id'),
                'field_id': task_dict.get('field_id'),
                'field_name': task_dict.get('field_name'),
                'category': category,
                'title': task_dict.get('title'),
                'description': task_dict.get('description'),
                'detailed_instructions': task_dict.get('detailed_instructions'),
                'scheduled_date': scheduled_date,
                'time_window': task_dict.get('time_window'),
                'estimated_duration_minutes': task_dict.get('estimated_duration_minutes'),
                'priority': priority,
                'status': 'confirmed',
                'triggered_by_condition': task_dict.get('triggered_by_condition'),
                'triggered_by_diagnosis_confidence': task_dict.get('triggered_by_diagnosis_confidence'),
                'resources_needed': task_dict.get('resources_needed', []),
                'estimated_cost': task_dict.get('estimated_cost'),
                'rationale': task_dict.get('rationale'),
                'expected_outcome': task_dict.get('expected_outcome'),
                'created_at': datetime.now().isoformat()
            }

            result = supabase.table('tasks').insert(task_data).execute()

            return self._to_task(result.data[0]) if result.data else None
        except Exception as e:
            logger.error(f"Error creating task from proposed: {e}")
            return None

    async def update_task(self, task_id: str, user_id: str, **kwargs) -> Optional[Task]:
        """Update a task."""
        try:
            update_data = {}

            allowed_fields = [
                'title', 'description', 'detailed_instructions', 'scheduled_date',
                'time_window', 'estimated_duration_minutes', 'priority', 'status',
                'resources_needed', 'estimated_cost', 'completed_at'
            ]

            for field in allowed_fields:
                if field in kwargs:
                    value = kwargs[field]
                    # Handle date objects
                    if isinstance(value, (date, datetime)):
                        value = value.isoformat()
                    # Handle enums
                    if hasattr(value, 'value'):
                        value = value.value
                    update_data[field] = value

            if not update_data:
                return await self.get_task(task_id, user_id)

            result = supabase.table('tasks')\
                .update(update_data)\
                .eq('id', task_id)\
                .eq('user_id', user_id)\
                .execute()

            return self._to_task(result.data[0]) if result.data else None
        except Exception as e:
            logger.error(f"Error updating task {task_id}: {e}")
            return None

    async def delete_task(self, task_id: str, user_id: str) -> bool:
        """Delete a task."""
        try:
            result = supabase.table('tasks')\
                .delete()\
                .eq('id', task_id)\
                .eq('user_id', user_id)\
                .execute()

            return len(result.data) > 0
        except Exception as e:
            logger.error(f"Error deleting task {task_id}: {e}")
            return False

    async def get_proposed_tasks_by_session(self, session_id: str) -> List[Task]:
        """Get proposed tasks by session."""
        try:
            result = supabase.table('tasks')\
                .select('*')\
                .eq('session_id', session_id)\
                .eq('status', 'proposed')\
                .execute()

            return [self._to_task(data) for data in result.data]
        except Exception as e:
            logger.error(f"Error getting proposed tasks for session {session_id}: {e}")
            return []

    async def complete_task(self, task_id: str, user_id: str) -> Optional[Task]:
        """Mark a task as completed."""
        return await self.update_task(
            task_id,
            user_id,
            status='completed',
            completed_at=datetime.now()
        )

    def _to_task(self, data: Dict[str, Any]) -> Task:
        """Convert database row to Task model."""
        return Task(
            id=data['id'],
            user_id=data['user_id'],
            farm_id=data.get('farm_id'),
            field_id=data.get('field_id'),
            field_name=data.get('field_name'),
            category=data.get('category', 'other'),
            title=data.get('title', ''),
            description=data.get('description'),
            detailed_instructions=data.get('detailed_instructions'),
            scheduled_date=data['scheduled_date'],
            time_window=data.get('time_window'),
            estimated_duration_minutes=data.get('estimated_duration_minutes'),
            priority=data.get('priority', 'medium'),
            status=data.get('status', 'pending'),
            triggered_by_condition=data.get('triggered_by_condition'),
            triggered_by_diagnosis_confidence=data.get('triggered_by_diagnosis_confidence'),
            resources_needed=data.get('resources_needed', []),
            estimated_cost=data.get('estimated_cost'),
            rationale=data.get('rationale'),
            expected_outcome=data.get('expected_outcome'),
            completed_at=data.get('completed_at'),
            created_at=data.get('created_at'),
            session_id=data.get('session_id')
        )


task_service = TaskService()


# ═══════════════════════════════════════════════════════════════════════════════
# DIAGNOSTIC SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class DiagnosticService:
    """Service for diagnostic operations."""

    async def get_dashboard_data(
        self,
        user_id: str,
        farm_id: str = None
    ) -> Dict[str, Any]:
        """
        Get dashboard diagnostic data.

        Returns summary of field health status.
        """
        try:
            # Get farms
            if farm_id:
                farms = [await farm_service.get_farm(farm_id)]
                farms = [f for f in farms if f]
            else:
                farms = await farm_service.list_farms(user_id)

            if not farms:
                return {
                    "summary": {
                        "healthy": 0,
                        "attention_needed": 0,
                        "critical": 0,
                        "total_fields": 0
                    },
                    "fields": [],
                    "last_updated": None
                }

            fields_data = []
            summary = {"healthy": 0, "attention_needed": 0, "critical": 0, "total_fields": 0}
            last_updated = None

            for farm in farms:
                fields = await farm_service.get_farm_fields(farm.id)

                for field in fields:
                    summary["total_fields"] += 1

                    # Determine health status from indices
                    status = "healthy"
                    if field.current_indices:
                        ndvi = field.current_indices.ndvi
                        if ndvi is not None:
                            if ndvi < 0.3:
                                status = "critical"
                            elif ndvi < 0.5:
                                status = "attention_needed"

                        if field.current_indices.date:
                            if last_updated is None or field.current_indices.date > last_updated:
                                last_updated = field.current_indices.date

                    summary[status] = summary.get(status, 0) + 1

                    fields_data.append({
                        "field_id": field.id,
                        "field_name": field.name,
                        "farm_id": farm.id,
                        "farm_name": farm.farm_name,
                        "status": status,
                        "crop": field.crop_id,
                        "growth_stage": field.current_growth_stage,
                        "indices": field.current_indices.model_dump() if field.current_indices else None
                    })

            return {
                "summary": summary,
                "fields": fields_data,
                "last_updated": last_updated.isoformat() if last_updated else None
            }
        except Exception as e:
            logger.error(f"Error getting dashboard data: {e}")
            return {
                "summary": {"healthy": 0, "attention_needed": 0, "critical": 0, "total_fields": 0},
                "fields": [],
                "last_updated": None,
                "error": str(e)
            }

    async def run_diagnostics_for_farm(
        self,
        farm_id: str,
        user_id: str,
        force_refresh: bool = False
    ) -> List[Dict[str, Any]]:
        """
        Run diagnostics for a farm.

        This invokes the diagnostic agent for each field.
        """
        try:
            from app.AI_AGENTS.agents.diagnostic.graph import diagnostic_agent

            fields = await farm_service.get_farm_fields(farm_id)
            results = []

            for field in fields:
                # Build index observations
                index_observations = {}

                # Ensure days_since_previous is an integer
                days_since = field.days_since_previous
                if hasattr(days_since, 'days'):
                    days_since = days_since.days
                elif days_since is None:
                    days_since = 5

                if field.current_indices:
                    indices_dict = field.current_indices.model_dump()
                    for idx_name, value in indices_dict.items():
                        if idx_name != 'observation_date' and value is not None:
                            previous_value = None
                            if field.previous_indices:
                                previous_value = getattr(field.previous_indices, idx_name, None)

                            index_observations[idx_name] = {
                                "index_id": idx_name,
                                "value": value,
                                "previous_value": previous_value,
                                "days_since_previous": days_since
                            }

                # Build diagnostic state
                diagnostic_state = {
                    "field_id": field.id,
                    "field_name": field.name,
                    "crop_id": field.crop_id or "wheat",
                    "growth_stage_id": field.current_growth_stage or "bbch_21_30",
                    "region_id": field.region_id or "default",
                    "index_observations": index_observations,
                    "threshold_profile": None,
                    "classified_indices": {},
                    "candidate_conditions": [],
                    "scored_candidates": [],
                    "diagnoses": [],
                    "primary_diagnosis": None,
                    "overall_severity": "healthy",
                    "interventions": [],
                    "summary_text": "",
                    "detailed_analysis": "",
                    "error": None
                }

                try:
                    result = await diagnostic_agent.ainvoke(diagnostic_state)
                    results.append({
                        "field_id": field.id,
                        "field_name": field.name,
                        "diagnoses": result.get('diagnoses', []),
                        "overall_severity": result.get('overall_severity', 'healthy'),
                        "summary": result.get('summary_text', ''),
                        "interventions": result.get('interventions', [])
                    })
                except Exception as diag_error:
                    logger.error(f"Diagnostic error for field {field.id}: {diag_error}")
                    results.append({
                        "field_id": field.id,
                        "field_name": field.name,
                        "diagnoses": [],
                        "overall_severity": "unknown",
                        "summary": f"Error running diagnostics: {str(diag_error)}",
                        "interventions": []
                    })

            return results
        except Exception as e:
            logger.error(f"Error running diagnostics for farm {farm_id}: {e}")
            return []


diagnostic_service = DiagnosticService()


# ═══════════════════════════════════════════════════════════════════════════════
# TASK GENERATION SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class TaskGenerationService:
    """Service for AI-powered task generation."""

    async def generate_tasks(
        self,
        user_id: str,
        farm_id: str,
        planning_horizon_days: int = 7,
        field_ids: List[str] = None
    ) -> Dict[str, Any]:
        """
        Generate task plan using AI agents.

        Returns proposed tasks organized by date.
        """
        try:
            from app.AI_AGENTS.agents.orchestrator.graph import orchestrator_graph
            from app.AI_AGENTS.agents.orchestrator.state import Intent
            from langchain_core.messages import HumanMessage

            session_id = f"plan_{user_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

            # Build orchestrator state
            initial_state = {
                "messages": [HumanMessage(content=f"Generate a {planning_horizon_days}-day task plan for my farm")],
                "user_id": user_id,
                "farm_id": farm_id,
                "selected_field_ids": field_ids,
                "current_intent": Intent.TASK_PLANNING,
                "intent_confidence": 1.0,
                "planning_horizon_days": planning_horizon_days,
                "proposed_tasks": [],
                "tasks_pending_confirmation": False,
                "diagnoses": [],
                "retrieved_context": None,
                "graph_context": None,
                "weather_forecast": None,
                "response": None,
                "needs_clarification": False,
                "clarification_question": None,
                "awaiting_user_input": False,
                "workflow_complete": False,
                "error": None
            }

            config = {"configurable": {"thread_id": session_id}}
            result = await orchestrator_graph.ainvoke(initial_state, config)

            # Organize tasks by date
            tasks_by_date = {}
            proposed_tasks = result.get('proposed_tasks', [])

            for task in proposed_tasks:
                if hasattr(task, 'model_dump'):
                    task_dict = task.model_dump()
                elif isinstance(task, dict):
                    task_dict = task
                else:
                    continue

                scheduled_date = task_dict.get('scheduled_date')
                if isinstance(scheduled_date, date):
                    scheduled_date = scheduled_date.isoformat()

                if scheduled_date not in tasks_by_date:
                    tasks_by_date[scheduled_date] = []

                tasks_by_date[scheduled_date].append(task_dict)

            return {
                "session_id": session_id,
                "tasks_by_date": tasks_by_date,
                "total_tasks": len(proposed_tasks),
                "planning_horizon_days": planning_horizon_days,
                "response": result.get('response', '')
            }
        except Exception as e:
            logger.error(f"Error generating tasks: {e}")
            return {
                "session_id": "",
                "tasks_by_date": {},
                "total_tasks": 0,
                "error": str(e)
            }

    async def confirm_tasks(
        self,
        user_id: str,
        session_id: str,
        confirmed_task_ids: List[str],
        rejected_task_ids: List[str] = None,
        modifications: Dict[str, Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Confirm, reject, or modify proposed tasks.

        Creates confirmed tasks in the database.
        """
        try:
            confirmed_count = 0
            rejected_count = 0
            modified_count = 0

            rejected_task_ids = rejected_task_ids or []
            modifications = modifications or {}

            # Get proposed tasks for this session
            proposed = await task_service.get_proposed_tasks_by_session(session_id)

            for task in proposed:
                if task.id in rejected_task_ids:
                    # Mark as rejected (or delete)
                    await task_service.update_task(task.id, user_id, status='rejected')
                    rejected_count += 1
                elif task.id in modifications:
                    # Apply modifications and confirm
                    mods = modifications[task.id]
                    mods['status'] = 'confirmed'
                    await task_service.update_task(task.id, user_id, **mods)
                    modified_count += 1
                elif task.id in confirmed_task_ids:
                    # Confirm as-is
                    await task_service.update_task(task.id, user_id, status='confirmed')
                    confirmed_count += 1

            return {
                "confirmed": confirmed_count,
                "rejected": rejected_count,
                "modified": modified_count,
                "session_id": session_id
            }
        except Exception as e:
            logger.error(f"Error confirming tasks: {e}")
            return {
                "confirmed": 0,
                "rejected": 0,
                "modified": 0,
                "error": str(e)
            }


task_generation_service = TaskGenerationService()


# ═══════════════════════════════════════════════════════════════════════════════
# USER SERVICE
# ═══════════════════════════════════════════════════════════════════════════════

class UserService:
    """Service for user operations."""

    async def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        """
        Get user by ID.

        Note: This currently returns a mock user.
        Replace with Supabase auth or users table query.
        """
        try:
            # Try to get from users table if it exists
            result = supabase.table('users')\
                .select('*')\
                .eq('id', user_id)\
                .single()\
                .execute()

            if result.data:
                return result.data
            return None
        except Exception as e:
            # Table might not exist, return mock user
            if 'relation "users" does not exist' in str(e):
                logger.debug("Users table does not exist, returning mock user")
                return {
                    "id": user_id,
                    "email": f"{user_id}@example.com",
                    "name": "User",
                    "default_farm_id": None
                }
            logger.error(f"Error getting user {user_id}: {e}")
            return None

    async def get_user_farms(self, user_id: str) -> List[Farm]:
        """Get all farms belonging to a user."""
        return await farm_service.list_farms(user_id)


user_service = UserService()
