"""
Task Planner Agent Nodes
========================
Node functions for the task planning workflow.

This implements intelligent task scheduling that:
1. Converts diagnoses into task candidates
2. Adds routine monitoring tasks
3. Schedules based on weather suitability
4. Generates detailed instructions
5. Calculates resource requirements
"""

from typing import Dict, Any, List
from datetime import date, timedelta
import uuid
import json

from app.AI_AGENTS.agents.task_planner.state import TaskPlannerState
from app.AI_AGENTS.agents.orchestrator.state import (
    ProposedTask,
    TaskCategory,
    TaskPriority,
    TaskStatus
)
from app.AI_AGENTS.graph_db.client import neo4j_client
from app.AI_AGENTS.core.llm import get_analysis_llm
from app.AI_AGENTS.core.weather import weather_client

llm = get_analysis_llm()


async def analyze_diagnoses_for_tasks(state: TaskPlannerState) -> Dict[str, Any]:
    """
    Convert diagnoses into task candidates.
    
    Each diagnosis with issues generates potential intervention tasks.
    """
    diagnoses = state.get('diagnoses', [])
    task_candidates = []
    
    for diagnosis in diagnoses:
        if diagnosis.get('severity') == 'healthy':
            continue
        
        # Get interventions from knowledge graph
        interventions = await _get_interventions_from_graph(
            stress_condition_id=diagnosis.get('stress_condition_id'),
            region_id=diagnosis.get('region_id', 'usa_midwest')
        )
        
        for intervention in interventions:
            task_candidates.append({
                "source": "diagnosis",
                "field_id": diagnosis.get('field_id'),
                "field_name": diagnosis.get('field_name'),
                "diagnosis": diagnosis,
                "intervention": intervention,
                "priority": _calculate_priority(diagnosis)
            })
    
    return {"task_candidates": task_candidates}


async def add_routine_tasks(state: TaskPlannerState) -> Dict[str, Any]:
    """
    Add routine monitoring and maintenance tasks.
    
    Includes regular scouting and monitoring regardless of diagnoses.
    """
    fields_data = state.get('fields_data', [])
    existing_candidates = state.get('task_candidates', [])
    
    routine_tasks = []
    
    for field in fields_data:
        field_id = field.get('id')
        field_name = field.get('name', field_id)
        
        # Add scouting task
        routine_tasks.append({
            "source": "routine",
            "field_id": field_id,
            "field_name": field_name,
            "task_type": "scouting",
            "priority": TaskPriority.MEDIUM,
            "rationale": "Regular field scouting recommended every 7-10 days"
        })
        
        # Add monitoring task
        routine_tasks.append({
            "source": "routine",
            "field_id": field_id,
            "field_name": field_name,
            "task_type": "monitoring",
            "priority": TaskPriority.LOW,
            "rationale": "Monitor growth stage progression"
        })
    
    return {"task_candidates": existing_candidates + routine_tasks}


async def schedule_tasks(state: TaskPlannerState) -> Dict[str, Any]:
    """
    Schedule tasks across the planning horizon.
    
    Considers:
    - Weather suitability for each task type
    - Task priority (critical tasks scheduled ASAP)
    - Existing tasks to avoid overloading days
    - User preferences for max tasks per day
    """
    task_candidates = state.get('task_candidates', [])
    weather_forecast = state.get('weather_forecast', {})
    existing_tasks = state.get('existing_tasks', [])
    planning_days = state.get('planning_horizon_days', 7)
    start_date = state.get('start_date', date.today())
    user_prefs = state.get('user_preferences', {})
    
    # Analyze weather for scheduling
    weather_suitability = weather_client.analyze_for_task_scheduling(
        weather_forecast, 
        planning_days
    )
    
    # Build existing task map
    existing_by_date = {}
    for task in existing_tasks:
        task_date = str(task.get('scheduled_date', ''))
        if task_date not in existing_by_date:
            existing_by_date[task_date] = []
        existing_by_date[task_date].append(task)
    
    # Sort candidates by priority
    sorted_candidates = sorted(
        task_candidates,
        key=lambda x: _priority_sort_key(x.get('priority', TaskPriority.MEDIUM)),
        reverse=True
    )
    
    proposed_tasks = []
    tasks_by_date = {
        str(start_date + timedelta(days=i)): []
        for i in range(planning_days)
    }
    
    max_tasks_per_day = user_prefs.get('max_tasks_per_day', 5) if user_prefs else 5
    
    for candidate in sorted_candidates:
        task = await _create_task_from_candidate(
            candidate,
            weather_suitability,
            start_date,
            planning_days
        )
        
        if task:
            scheduled_date = str(task.scheduled_date)
            
            # Check day capacity
            day_tasks = tasks_by_date.get(scheduled_date, [])
            existing_day = existing_by_date.get(scheduled_date, [])
            
            if len(day_tasks) + len(existing_day) >= max_tasks_per_day:
                # Try to reschedule
                task = _reschedule_task(
                    task,
                    tasks_by_date,
                    existing_by_date,
                    max_tasks_per_day,
                    planning_days,
                    start_date
                )
            
            if task:
                proposed_tasks.append(task)
                scheduled_date = str(task.scheduled_date)
                if scheduled_date in tasks_by_date:
                    tasks_by_date[scheduled_date].append(task)
    
    return {
        "proposed_tasks": proposed_tasks,
        "task_schedule": tasks_by_date
    }


async def generate_task_details(state: TaskPlannerState) -> Dict[str, Any]:
    """
    Generate detailed instructions for each task using LLM.
    
    Creates actionable, specific guidance for farmers.
    """
    proposed_tasks = state.get('proposed_tasks', [])
    weather_forecast = state.get('weather_forecast', {})
    
    detailed_tasks = []
    
    for task in proposed_tasks:
        task_date = str(task.scheduled_date) if hasattr(task, 'scheduled_date') else str(task.get('scheduled_date'))
        
        # Get weather for the scheduled date
        day_weather = {}
        for day in weather_forecast.get('daily', []):
            if day.get('date') == task_date:
                day_weather = day
                break
        
        prompt = f"""Generate detailed, actionable instructions for this farm task.

Task: {task.title if hasattr(task, 'title') else task.get('title')}
Category: {task.category.value if hasattr(task, 'category') and hasattr(task.category, 'value') else task.get('category')}
Field: {task.field_name if hasattr(task, 'field_name') else task.get('field_name')}
Scheduled Date: {task_date}
Priority: {task.priority.value if hasattr(task, 'priority') and hasattr(task.priority, 'value') else task.get('priority')}
Rationale: {task.rationale if hasattr(task, 'rationale') else task.get('rationale')}

Weather: {json.dumps(day_weather, default=str)}

Generate:
1. Step-by-step instructions (3-5 steps)
2. Specific timing recommendations
3. What to look for / expected outcomes
4. Weather-related precautions
5. Estimated time to complete

Be specific and practical. Farmer-friendly language."""

        response = await llm.ainvoke([{"role": "user", "content": prompt}])
        
        if hasattr(task, 'detailed_instructions'):
            task.detailed_instructions = response.content
        else:
            task['detailed_instructions'] = response.content
        
        detailed_tasks.append(task)
    
    return {"proposed_tasks": detailed_tasks}


async def calculate_resources(state: TaskPlannerState) -> Dict[str, Any]:
    """
    Calculate resource requirements for the plan.
    
    Aggregates time and resource needs across all tasks.
    """
    proposed_tasks = state.get('proposed_tasks', [])
    
    total_time = 0
    resources_needed = {}
    
    for task in proposed_tasks:
        # Sum up time
        duration = task.estimated_duration_minutes if hasattr(task, 'estimated_duration_minutes') else task.get('estimated_duration_minutes', 30)
        total_time += duration or 30
        
        # Aggregate resources
        task_resources = task.resources_needed if hasattr(task, 'resources_needed') else task.get('resources_needed', [])
        for resource in task_resources:
            if resource not in resources_needed:
                resources_needed[resource] = 0
            resources_needed[resource] += 1
    
    return {
        "resource_requirements": resources_needed,
        "estimated_total_time": total_time
    }


async def generate_plan_summary(state: TaskPlannerState) -> Dict[str, Any]:
    """
    Generate a summary of the plan.
    """
    proposed_tasks = state.get('proposed_tasks', [])
    total_time = state.get('estimated_total_time', 0)
    planning_days = state.get('planning_horizon_days', 7)
    
    # Group by category
    by_category = {}
    for task in proposed_tasks:
        cat = task.category.value if hasattr(task, 'category') and hasattr(task.category, 'value') else task.get('category', 'other')
        if cat not in by_category:
            by_category[cat] = 0
        by_category[cat] += 1
    
    # Group by priority
    by_priority = {}
    for task in proposed_tasks:
        pri = task.priority.value if hasattr(task, 'priority') and hasattr(task.priority, 'value') else task.get('priority', 'medium')
        if pri not in by_priority:
            by_priority[pri] = 0
        by_priority[pri] += 1
    
    summary = f"""**Task Plan Summary ({planning_days} days)**

📋 **Total Tasks:** {len(proposed_tasks)}
⏱️ **Estimated Total Time:** {total_time // 60}h {total_time % 60}m

**By Priority:**
{chr(10).join([f"- {pri.title()}: {count}" for pri, count in by_priority.items()])}

**By Category:**
{chr(10).join([f"- {cat.replace('_', ' ').title()}: {count}" for cat, count in by_category.items()])}
"""
    
    return {"plan_summary": summary}


# ═══════════════════════════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════

async def _get_interventions_from_graph(
    stress_condition_id: str,
    region_id: str
) -> List[Dict[str, Any]]:
    """Get interventions from knowledge graph."""
    
    if not stress_condition_id:
        return []
    
    query = """
    MATCH (s:StressCondition {id: $stress_id})-[r:TREATED_BY]->(p:InterventionProtocol)
    WHERE $region IN p.applicable_regions
    RETURN p.id as id,
           p.name as name,
           p.type as type,
           p.rate as rate,
           p.timing as timing,
           p.application_method as method,
           r.priority as priority
    ORDER BY r.priority ASC
    LIMIT 3
    """
    
    try:
        results = await neo4j_client.execute_query(query, {
            "stress_id": stress_condition_id,
            "region": region_id
        })
        return results
    except Exception:
        return []


def _calculate_priority(diagnosis: Dict[str, Any]) -> TaskPriority:
    """Calculate task priority from diagnosis severity."""
    
    severity = diagnosis.get('severity', 'mild')
    confidence = diagnosis.get('confidence', 0.5)
    
    if severity == 'critical' or (severity == 'severe' and confidence > 0.8):
        return TaskPriority.CRITICAL
    elif severity == 'severe' or (severity == 'moderate' and confidence > 0.8):
        return TaskPriority.HIGH
    elif severity == 'moderate':
        return TaskPriority.MEDIUM
    else:
        return TaskPriority.LOW


def _priority_sort_key(priority) -> int:
    """Convert priority to sortable int."""
    if isinstance(priority, TaskPriority):
        priority = priority.value
    
    priority_map = {
        'critical': 4,
        'high': 3,
        'medium': 2,
        'low': 1
    }
    return priority_map.get(str(priority).lower(), 0)


async def _create_task_from_candidate(
    candidate: Dict[str, Any],
    weather_suitability: Dict[str, Dict[str, bool]],
    start_date: date,
    planning_days: int
) -> ProposedTask:
    """Create a ProposedTask from a candidate."""
    
    source = candidate.get('source')
    field_id = candidate['field_id']
    field_name = candidate['field_name']
    priority = candidate.get('priority', TaskPriority.MEDIUM)
    
    if source == 'diagnosis':
        intervention = candidate.get('intervention', {})
        diagnosis = candidate.get('diagnosis', {})
        
        category = _map_intervention_to_category(intervention.get('type', 'other'))
        
        best_date = _find_best_date(
            category=category,
            priority=priority,
            weather_suitability=weather_suitability,
            start_date=start_date,
            planning_days=planning_days
        )
        
        return ProposedTask(
            id=str(uuid.uuid4()),
            field_id=field_id,
            field_name=field_name,
            category=category,
            title=intervention.get('name', 'Intervention Task'),
            description=intervention.get('description', ''),
            detailed_instructions="",
            scheduled_date=best_date,
            time_window=_get_optimal_time_window(category, weather_suitability.get(str(best_date), {})),
            estimated_duration_minutes=60,
            priority=priority if isinstance(priority, TaskPriority) else TaskPriority.MEDIUM,
            triggered_by_condition=diagnosis.get('stress_condition_id'),
            triggered_by_diagnosis_confidence=diagnosis.get('confidence'),
            resources_needed=[],
            rationale=f"Recommended to address {diagnosis.get('stress_name', 'detected issue')} (confidence: {diagnosis.get('confidence', 0):.0%})",
            expected_outcome="Improvement expected within 7-10 days",
            status=TaskStatus.PROPOSED
        )
    
    elif source == 'routine':
        task_type = candidate.get('task_type', 'monitoring')
        category = TaskCategory.SCOUTING if task_type == 'scouting' else TaskCategory.MONITORING
        
        best_date = _find_best_date(
            category=category,
            priority=priority if isinstance(priority, TaskPriority) else TaskPriority.MEDIUM,
            weather_suitability=weather_suitability,
            start_date=start_date,
            planning_days=planning_days
        )
        
        return ProposedTask(
            id=str(uuid.uuid4()),
            field_id=field_id,
            field_name=field_name,
            category=category,
            title=f"{'Field Scouting' if task_type == 'scouting' else 'Growth Monitoring'} - {field_name}",
            description=candidate.get('rationale', ''),
            detailed_instructions="",
            scheduled_date=best_date,
            time_window="morning",
            estimated_duration_minutes=30,
            priority=priority if isinstance(priority, TaskPriority) else TaskPriority.MEDIUM,
            rationale=candidate.get('rationale', 'Routine task'),
            expected_outcome="Updated field observations",
            status=TaskStatus.PROPOSED
        )
    
    return None


def _find_best_date(
    category: TaskCategory,
    priority: TaskPriority,
    weather_suitability: Dict[str, Dict[str, bool]],
    start_date: date,
    planning_days: int
) -> date:
    """Find the best date for a task based on weather and priority."""
    
    weather_key_map = {
        TaskCategory.IRRIGATION: "irrigation_needed",
        TaskCategory.FERTILIZATION: "fertilization_optimal",
        TaskCategory.PEST_MANAGEMENT: "spraying_suitable",
        TaskCategory.DISEASE_MANAGEMENT: "spraying_suitable",
        TaskCategory.HARVEST: "harvest_suitable",
        TaskCategory.SCOUTING: "scouting_suitable",
        TaskCategory.MONITORING: "scouting_suitable",
        TaskCategory.SOIL_MANAGEMENT: "field_work_suitable",
        TaskCategory.PLANTING: "field_work_suitable",
    }
    
    weather_key = weather_key_map.get(category, "outdoor_suitable")
    
    # Critical tasks: schedule ASAP
    if priority in [TaskPriority.CRITICAL, TaskPriority.HIGH]:
        for i in range(min(3, planning_days)):
            check_date = start_date + timedelta(days=i)
            date_str = str(check_date)
            if date_str in weather_suitability and weather_suitability[date_str].get(weather_key, True):
                return check_date
        return start_date + timedelta(days=1)
    
    # Medium/Low: find optimal weather day
    for i in range(planning_days):
        check_date = start_date + timedelta(days=i)
        date_str = str(check_date)
        if date_str in weather_suitability and weather_suitability[date_str].get(weather_key, False):
            return check_date
    
    return start_date + timedelta(days=planning_days // 2)


def _get_optimal_time_window(
    category: TaskCategory,
    day_weather: Dict[str, Any]
) -> str:
    """Determine optimal time window for task."""
    
    temp_max = day_weather.get('temperature_max', 25)
    
    if category in [TaskCategory.PEST_MANAGEMENT, TaskCategory.DISEASE_MANAGEMENT]:
        return "early_morning"
    
    if category == TaskCategory.IRRIGATION:
        return "evening" if temp_max > 30 else "any"
    
    if category in [TaskCategory.SCOUTING, TaskCategory.MONITORING]:
        return "morning"
    
    if category == TaskCategory.FERTILIZATION:
        return "morning"
    
    return "any"


def _map_intervention_to_category(intervention_type: str) -> TaskCategory:
    """Map intervention type to task category."""
    
    mapping = {
        "irrigation": TaskCategory.IRRIGATION,
        "fertilization": TaskCategory.FERTILIZATION,
        "chemical": TaskCategory.DISEASE_MANAGEMENT,
        "biological": TaskCategory.PEST_MANAGEMENT,
        "cultural": TaskCategory.SOIL_MANAGEMENT,
        "monitoring": TaskCategory.MONITORING,
    }
    
    return mapping.get(intervention_type.lower(), TaskCategory.OTHER)


def _reschedule_task(
    task: ProposedTask,
    tasks_by_date: Dict[str, List],
    existing_by_date: Dict[str, List],
    max_per_day: int,
    planning_days: int,
    start_date: date
) -> ProposedTask:
    """Try to reschedule a task to a less busy day."""
    
    for i in range(planning_days):
        check_date = start_date + timedelta(days=i)
        date_str = str(check_date)
        
        current_count = len(tasks_by_date.get(date_str, [])) + len(existing_by_date.get(date_str, []))
        
        if current_count < max_per_day:
            task.scheduled_date = check_date
            return task
    
    return task
