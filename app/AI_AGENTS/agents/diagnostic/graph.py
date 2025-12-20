from langgraph.graph import StateGraph, END

from app.AI_AGENTS.agents.diagnostic.state import DiagnosticState
from app.AI_AGENTS.agents.diagnostic.nodes import (
    load_threshold_profiles,
    classify_indices,
    get_candidate_conditions,
    score_candidates,
    resolve_diagnoses,
    get_interventions,
    generate_summary,
)

def create_diagnostic_graph():
    workflow = StateGraph(DiagnosticState)

    workflow.add_node("load_thresholds", load_threshold_profiles)
    workflow.add_node("classify_indices", classify_indices)
    workflow.add_node("get_candidate_conditions", get_candidate_conditions)
    workflow.add_node("score_candidates", score_candidates)
    workflow.add_node("resolve_diagnoses", resolve_diagnoses)
    workflow.add_node("get_interventions", get_interventions)
    workflow.add_node("generate_summary", generate_summary)

    workflow.set_entry_point("load_thresholds")

    workflow.add_edge("load_thresholds", "classify_indices")
    workflow.add_edge("classify_indices", "get_candidate_conditions")
    workflow.add_edge("get_candidate_conditions", "score_candidates")
    workflow.add_edge("score_candidates", "resolve_diagnoses")
    workflow.add_edge("resolve_diagnoses", "get_interventions")
    workflow.add_edge("get_interventions", "generate_summary")
    workflow.add_edge("generate_summary", END)

    return workflow.compile()


diagnostic_agent = create_diagnostic_graph()