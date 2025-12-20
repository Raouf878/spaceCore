"""
Task Planner Agent State
========================
State definitions for the task planning agent.
"""

from typing import TypedDict, List, Optional, Dict, Any
from datetime import date


class TaskPlannerState(TypedDict):
    """
    State for the task planning agent.
    
    This agent converts diagnoses and field context into
    scheduled, actionable farm tasks.
    """
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INPUT - Context
    # ═══════════════════════════════════════════════════════════════════════════
    user_id: str
    farm_id: str
    field_ids: List[str]
    planning_horizon_days: int  # 3, 7, or 14
    start_date: date
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INPUT - Field data
    # ═══════════════════════════════════════════════════════════════════════════
    fields_data: List[Dict[str, Any]]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INPUT - Diagnoses to address
    # ═══════════════════════════════════════════════════════════════════════════
    diagnoses: List[Dict[str, Any]]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INPUT - Weather forecast
    # ═══════════════════════════════════════════════════════════════════════════
    weather_forecast: Dict[str, Any]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INPUT - Existing tasks (to avoid conflicts)
    # ═══════════════════════════════════════════════════════════════════════════
    existing_tasks: List[Dict[str, Any]]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INPUT - User preferences
    # ═══════════════════════════════════════════════════════════════════════════
    user_preferences: Optional[Dict[str, Any]]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # PROCESSING - Task candidates
    # ═══════════════════════════════════════════════════════════════════════════
    task_candidates: List[Dict[str, Any]]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # OUTPUT - Generated plan
    # ═══════════════════════════════════════════════════════════════════════════
    proposed_tasks: List[Dict[str, Any]]
    task_schedule: Dict[str, List[Dict[str, Any]]]  # date -> tasks
    
    # ═══════════════════════════════════════════════════════════════════════════
    # OUTPUT - Resource summary
    # ═══════════════════════════════════════════════════════════════════════════
    resource_requirements: Dict[str, Any]
    estimated_total_time: int  # minutes
    
    # ═══════════════════════════════════════════════════════════════════════════
    # OUTPUT - Summary
    # ═══════════════════════════════════════════════════════════════════════════
    plan_summary: Optional[str]
    plan_rationale: Optional[str]
