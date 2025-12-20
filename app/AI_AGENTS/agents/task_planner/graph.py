"""
Task Planner Agent Graph
========================
LangGraph definition for the task planning agent.

This agent creates scheduled farm tasks:

    START
      │
      ▼
    analyze_diagnoses ──► Convert diagnoses to task candidates
      │
      ▼
    add_routine_tasks ──► Add scouting/monitoring tasks
      │
      ▼
    schedule_tasks ──► Schedule based on weather & priority
      │
      ▼
    generate_details ──► Create detailed instructions
      │
      ▼
    calculate_resources ──► Sum up resource needs
      │
      ▼
    generate_summary ──► Create plan summary
      │
      ▼
     END
"""

from langgraph.graph import StateGraph, END

from app.AI_AGENTS.agents.task_planner.state import TaskPlannerState
from app.AI_AGENTS.agents.task_planner.nodes import (
    analyze_diagnoses_for_tasks,
    add_routine_tasks,
    schedule_tasks,
    generate_task_details,
    calculate_resources,
    generate_plan_summary
)


def create_task_planner_graph():
    """
    Create the task planning agent graph.
    
    This is a linear pipeline that:
    1. Analyzes diagnoses to generate intervention tasks
    2. Adds routine monitoring tasks
    3. Schedules tasks based on weather and priority
    4. Generates detailed instructions
    5. Calculates resource requirements
    6. Creates a plan summary
    
    Returns:
        Compiled LangGraph
    """
    
    workflow = StateGraph(TaskPlannerState)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ADD NODES
    # ═══════════════════════════════════════════════════════════════════════════
    
    workflow.add_node("analyze_diagnoses", analyze_diagnoses_for_tasks)
    workflow.add_node("add_routine_tasks", add_routine_tasks)
    workflow.add_node("schedule_tasks", schedule_tasks)
    workflow.add_node("generate_details", generate_task_details)
    workflow.add_node("calculate_resources", calculate_resources)
    workflow.add_node("generate_summary", generate_plan_summary)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # SET ENTRY POINT
    # ═══════════════════════════════════════════════════════════════════════════
    
    workflow.set_entry_point("analyze_diagnoses")
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ADD EDGES (Linear flow)
    # ═══════════════════════════════════════════════════════════════════════════
    
    workflow.add_edge("analyze_diagnoses", "add_routine_tasks")
    workflow.add_edge("add_routine_tasks", "schedule_tasks")
    workflow.add_edge("schedule_tasks", "generate_details")
    workflow.add_edge("generate_details", "calculate_resources")
    workflow.add_edge("calculate_resources", "generate_summary")
    workflow.add_edge("generate_summary", END)
    
    return workflow.compile()


# ═══════════════════════════════════════════════════════════════════════════════
# DEFAULT INSTANCE
# ═══════════════════════════════════════════════════════════════════════════════

task_planner_agent = create_task_planner_graph()
