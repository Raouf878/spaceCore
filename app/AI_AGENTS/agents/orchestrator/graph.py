"""
Orchestrator Agent Graph
========================
Main LangGraph definition for the orchestrator agent.

This is the entry point for all user interactions. It:
1. Classifies user intent
2. Routes to specialist agents (Diagnostic, Task Planner, Advisory)
3. Handles task confirmation flow
4. Generates final responses
"""

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from typing import Literal

from app.AI_AGENTS.agents.orchestrator.state import OrchestratorState, Intent
from app.AI_AGENTS.agents.orchestrator.nodes import (
    classify_intent,
    load_context,
    run_diagnostic_agent,
    run_task_planner_agent,
    run_advisory_agent,
    handle_task_confirmation,
    generate_response
)


# ═══════════════════════════════════════════════════════════════════════════════
# ROUTING FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════

def route_by_intent(state: OrchestratorState) -> Literal[
    "load_context",
    "run_advisory",
    "handle_confirmation",
    "generate_response"
]:
    """
    Route based on classified intent.
    
    Determines which branch of the workflow to execute.
    """
    intent = state.get('current_intent')
    
    if intent == Intent.TASK_CONFIRMATION:
        return "handle_confirmation"
    
    if intent in [Intent.DIAGNOSTIC, Intent.TASK_PLANNING, Intent.FIELD_STATUS]:
        return "load_context"
    
    if intent == Intent.ADVISORY:
        return "run_advisory"
    
    return "generate_response"


def route_after_context(state: OrchestratorState) -> Literal[
    "run_diagnostic",
    "generate_response"
]:
    """
    Route after context is loaded.
    
    Most intents that load context need diagnostic analysis.
    """
    intent = state.get('current_intent')
    
    if intent in [Intent.DIAGNOSTIC, Intent.TASK_PLANNING, Intent.FIELD_STATUS]:
        return "run_diagnostic"
    
    return "generate_response"


def route_after_diagnostic(state: OrchestratorState) -> Literal[
    "run_task_planner",
    "generate_response"
]:
    """
    Route after diagnostic completes.
    
    Task planning needs the diagnostic results first.
    """
    intent = state.get('current_intent')
    
    if intent == Intent.TASK_PLANNING:
        return "run_task_planner"
    
    return "generate_response"


# ═══════════════════════════════════════════════════════════════════════════════
# GRAPH CONSTRUCTION
# ═══════════════════════════════════════════════════════════════════════════════

def create_orchestrator_graph(checkpointer=None):
    """
    Create the orchestrator LangGraph.
    
    Graph Structure:
    
    START
      │
      ▼
    classify_intent
      │
      ├─── TASK_CONFIRMATION ──► handle_confirmation ──► END
      │
      ├─── ADVISORY ──► run_advisory ──► END
      │
      └─── DIAGNOSTIC/TASK_PLANNING/FIELD_STATUS
           │
           ▼
         load_context
           │
           ▼
         run_diagnostic
           │
           ├─── TASK_PLANNING ──► run_task_planner ──► generate_response ──► END
           │
           └─── OTHER ──► generate_response ──► END
    
    Args:
        checkpointer: Optional checkpointer for conversation persistence.
                     If None, uses MemorySaver.
    
    Returns:
        Compiled LangGraph
    """
    
    workflow = StateGraph(OrchestratorState)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ADD NODES
    # ═══════════════════════════════════════════════════════════════════════════
    
    workflow.add_node("classify_intent", classify_intent)
    workflow.add_node("load_context", load_context)
    workflow.add_node("run_diagnostic", run_diagnostic_agent)
    workflow.add_node("run_task_planner", run_task_planner_agent)
    workflow.add_node("run_advisory", run_advisory_agent)
    workflow.add_node("handle_confirmation", handle_task_confirmation)
    workflow.add_node("generate_response", generate_response)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # SET ENTRY POINT
    # ═══════════════════════════════════════════════════════════════════════════
    
    workflow.set_entry_point("classify_intent")
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ADD EDGES
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Routing from intent classification
    workflow.add_conditional_edges(
        "classify_intent",
        route_by_intent,
        {
            "load_context": "load_context",
            "run_advisory": "run_advisory",
            "handle_confirmation": "handle_confirmation",
            "generate_response": "generate_response"
        }
    )
    
    # Routing after context load
    workflow.add_conditional_edges(
        "load_context",
        route_after_context,
        {
            "run_diagnostic": "run_diagnostic",
            "generate_response": "generate_response"
        }
    )
    
    # Routing after diagnostic
    workflow.add_conditional_edges(
        "run_diagnostic",
        route_after_diagnostic,
        {
            "run_task_planner": "run_task_planner",
            "generate_response": "generate_response"
        }
    )
    
    # Terminal edges
    workflow.add_edge("run_task_planner", "generate_response")
    workflow.add_edge("run_advisory", END)  # Advisory sets its own response
    workflow.add_edge("handle_confirmation", END)  # Confirmation sets its own response
    workflow.add_edge("generate_response", END)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # COMPILE
    # ═══════════════════════════════════════════════════════════════════════════
    
    if checkpointer is None:
        checkpointer = MemorySaver()
    
    return workflow.compile(checkpointer=checkpointer)


# ═══════════════════════════════════════════════════════════════════════════════
# DEFAULT INSTANCE
# ═══════════════════════════════════════════════════════════════════════════════

# Create default orchestrator graph
orchestrator_graph = create_orchestrator_graph()
"""
Orchestrator Agent Graph
========================
Main LangGraph definition for the orchestrator agent.

This is the entry point for all user interactions. It:
1. Classifies user intent
2. Routes to specialist agents (Diagnostic, Task Planner, Advisory)
3. Handles task confirmation flow
4. Generates final responses
"""

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from typing import Literal

from app.AI_AGENTS.agents.orchestrator.state import OrchestratorState, Intent
from app.AI_AGENTS.agents.orchestrator.nodes import (
    classify_intent,
    load_context,
    run_diagnostic_agent,
    run_task_planner_agent,
    run_advisory_agent,
    handle_task_confirmation,
    generate_response
)


# ═══════════════════════════════════════════════════════════════════════════════
# ROUTING FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════

def route_by_intent(state: OrchestratorState) -> Literal[
    "load_context",
    "run_advisory",
    "handle_confirmation",
    "generate_response"
]:
    """
    Route based on classified intent.
    
    Determines which branch of the workflow to execute.
    """
    intent = state.get('current_intent')
    
    if intent == Intent.TASK_CONFIRMATION:
        return "handle_confirmation"
    
    if intent in [Intent.DIAGNOSTIC, Intent.TASK_PLANNING, Intent.FIELD_STATUS]:
        return "load_context"
    
    if intent == Intent.ADVISORY:
        return "run_advisory"
    
    return "generate_response"


def route_after_context(state: OrchestratorState) -> Literal[
    "run_diagnostic",
    "generate_response"
]:
    """
    Route after context is loaded.
    
    Most intents that load context need diagnostic analysis.
    """
    intent = state.get('current_intent')
    
    if intent in [Intent.DIAGNOSTIC, Intent.TASK_PLANNING, Intent.FIELD_STATUS]:
        return "run_diagnostic"
    
    return "generate_response"


def route_after_diagnostic(state: OrchestratorState) -> Literal[
    "run_task_planner",
    "generate_response"
]:
    """
    Route after diagnostic completes.
    
    Task planning needs the diagnostic results first.
    """
    intent = state.get('current_intent')
    
    if intent == Intent.TASK_PLANNING:
        return "run_task_planner"
    
    return "generate_response"


# ═══════════════════════════════════════════════════════════════════════════════
# GRAPH CONSTRUCTION
# ═══════════════════════════════════════════════════════════════════════════════

def create_orchestrator_graph(checkpointer=None):
    """
    Create the orchestrator LangGraph.
    
    Graph Structure:
    
    START
      │
      ▼
    classify_intent
      │
      ├─── TASK_CONFIRMATION ──► handle_confirmation ──► END
      │
      ├─── ADVISORY ──► run_advisory ──► END
      │
      └─── DIAGNOSTIC/TASK_PLANNING/FIELD_STATUS
           │
           ▼
         load_context
           │
           ▼
         run_diagnostic
           │
           ├─── TASK_PLANNING ──► run_task_planner ──► generate_response ──► END
           │
           └─── OTHER ──► generate_response ──► END
    
    Args:
        checkpointer: Optional checkpointer for conversation persistence.
                     If None, uses MemorySaver.
    
    Returns:
        Compiled LangGraph
    """
    
    workflow = StateGraph(OrchestratorState)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ADD NODES
    # ═══════════════════════════════════════════════════════════════════════════
    
    workflow.add_node("classify_intent", classify_intent)
    workflow.add_node("load_context", load_context)
    workflow.add_node("run_diagnostic", run_diagnostic_agent)
    workflow.add_node("run_task_planner", run_task_planner_agent)
    workflow.add_node("run_advisory", run_advisory_agent)
    workflow.add_node("handle_confirmation", handle_task_confirmation)
    workflow.add_node("generate_response", generate_response)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # SET ENTRY POINT
    # ═══════════════════════════════════════════════════════════════════════════
    
    workflow.set_entry_point("classify_intent")
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ADD EDGES
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Routing from intent classification
    workflow.add_conditional_edges(
        "classify_intent",
        route_by_intent,
        {
            "load_context": "load_context",
            "run_advisory": "run_advisory",
            "handle_confirmation": "handle_confirmation",
            "generate_response": "generate_response"
        }
    )
    
    # Routing after context load
    workflow.add_conditional_edges(
        "load_context",
        route_after_context,
        {
            "run_diagnostic": "run_diagnostic",
            "generate_response": "generate_response"
        }
    )
    
    # Routing after diagnostic
    workflow.add_conditional_edges(
        "run_diagnostic",
        route_after_diagnostic,
        {
            "run_task_planner": "run_task_planner",
            "generate_response": "generate_response"
        }
    )
    
    # Terminal edges
    workflow.add_edge("run_task_planner", "generate_response")
    workflow.add_edge("run_advisory", END)  # Advisory sets its own response
    workflow.add_edge("handle_confirmation", END)  # Confirmation sets its own response
    workflow.add_edge("generate_response", END)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # COMPILE
    # ═══════════════════════════════════════════════════════════════════════════
    
    if checkpointer is None:
        checkpointer = MemorySaver()
    
    return workflow.compile(checkpointer=checkpointer)


# ═══════════════════════════════════════════════════════════════════════════════
# DEFAULT INSTANCE
# ═══════════════════════════════════════════════════════════════════════════════

# Create default orchestrator graph
orchestrator_graph = create_orchestrator_graph()
