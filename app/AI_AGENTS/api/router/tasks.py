"""
Tasks API Routes
================
Endpoints for task management and AI-powered task generation.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import date

from app.AI_AGENTS.api.dependency import get_current_user
from app.AI_AGENTS.models.user import User
from app.AI_AGENTS.services.farm_services import (
    task_service,
    task_generation_service,
    Task
)

router = APIRouter()


# PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPP
# REQUEST MODELS
# PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPP

class CreateTaskRequest(BaseModel):
    """Request to create a task manually."""
    farm_id: Optional[str] = None
    field_id: Optional[str] = None
    field_name: Optional[str] = None
    category: str = "other"
    title: str
    description: Optional[str] = None
    scheduled_date: date
    time_window: Optional[str] = None
    estimated_duration_minutes: Optional[int] = None
    priority: str = "medium"


class UpdateTaskRequest(BaseModel):
    """Request to update a task."""
    title: Optional[str] = None
    description: Optional[str] = None
    scheduled_date: Optional[date] = None
    time_window: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None


class GenerateTasksRequest(BaseModel):
    """Request to generate AI tasks."""
    farm_id: str
    planning_horizon_days: int = 7
    field_ids: Optional[List[str]] = None


class ConfirmTasksRequest(BaseModel):
    """Request to confirm/reject proposed tasks."""
    session_id: str
    confirmed_task_ids: List[str]
    rejected_task_ids: Optional[List[str]] = None
    modifications: Optional[Dict[str, Dict[str, Any]]] = None


# PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPP
# TASK CRUD ENDPOINTS
# PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPP

@router.get("/")
async def list_tasks(
    farm_id: Optional[str] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 50,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """List tasks with optional filters."""
    try:
        tasks = await task_service.list_tasks(
            user_id=current_user.id,
            farm_id=farm_id,
            status=status,
            category=category,
            limit=limit
        )
        return {
            "tasks": [t.model_dump() for t in tasks],
            "count": len(tasks)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/upcoming")
async def get_upcoming_tasks(
    farm_id: Optional[str] = None,
    days_ahead: int = 7,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Get tasks for the upcoming period."""
    try:
        tasks = await task_service.get_tasks_for_period(
            user_id=current_user.id,
            farm_id=farm_id,
            days_ahead=days_ahead
        )

        # Group by date
        by_date = {}
        for task in tasks:
            date_str = task.scheduled_date.isoformat() if isinstance(task.scheduled_date, date) else task.scheduled_date
            if date_str not in by_date:
                by_date[date_str] = []
            by_date[date_str].append(task.model_dump())

        return {
            "tasks_by_date": by_date,
            "total_tasks": len(tasks),
            "days_ahead": days_ahead
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{task_id}")
async def get_task(
    task_id: str,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Get a specific task."""
    try:
        task = await task_service.get_task(task_id, current_user.id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return task.model_dump()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/")
async def create_task(
    request: CreateTaskRequest,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Create a new task manually."""
    try:
        task = await task_service.create_task(
            user_id=current_user.id,
            **request.model_dump()
        )
        if not task:
            raise HTTPException(status_code=500, detail="Failed to create task")
        return {"task": task.model_dump(), "message": "Task created successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/{task_id}")
async def update_task(
    task_id: str,
    request: UpdateTaskRequest,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Update a task."""
    try:
        # Filter out None values
        updates = {k: v for k, v in request.model_dump().items() if v is not None}

        task = await task_service.update_task(
            task_id=task_id,
            user_id=current_user.id,
            **updates
        )
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return {"task": task.model_dump(), "message": "Task updated successfully"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{task_id}")
async def delete_task(
    task_id: str,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Delete a task."""
    try:
        success = await task_service.delete_task(task_id, current_user.id)
        if not success:
            raise HTTPException(status_code=404, detail="Task not found")
        return {"message": "Task deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{task_id}/complete")
async def complete_task(
    task_id: str,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """Mark a task as completed."""
    try:
        task = await task_service.complete_task(task_id, current_user.id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return {"task": task.model_dump(), "message": "Task marked as completed"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPP
# AI TASK GENERATION ENDPOINTS
# PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPP

@router.post("/generate")
async def generate_tasks(
    request: GenerateTasksRequest,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Generate AI-powered task recommendations.

    This runs the diagnostic and task planner agents to create
    a comprehensive work plan based on field conditions.
    """
    try:
        result = await task_generation_service.generate_tasks(
            user_id=current_user.id,
            farm_id=request.farm_id,
            planning_horizon_days=request.planning_horizon_days,
            field_ids=request.field_ids
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/confirm")
async def confirm_tasks(
    request: ConfirmTasksRequest,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Confirm, reject, or modify proposed tasks.

    After reviewing AI-generated tasks, use this endpoint to:
    - Confirm tasks you want to keep
    - Reject tasks you don't need
    - Modify tasks with changes
    """
    try:
        result = await task_generation_service.confirm_tasks(
            user_id=current_user.id,
            session_id=request.session_id,
            confirmed_task_ids=request.confirmed_task_ids,
            rejected_task_ids=request.rejected_task_ids,
            modifications=request.modifications
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
