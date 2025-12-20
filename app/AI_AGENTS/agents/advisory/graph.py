"""
Advisory Agent Graph
====================
LangGraph definition for the RAG-based advisory agent.

This agent uses hybrid retrieval for answering farmer questions:

    START
      │
      ▼
    analyze_query ──► Determine if retrieval needed
      │
      ├─── needs_retrieval=False ──► simple_response ──► END
      │
      └─── needs_retrieval=True
           │
           ▼
         retrieve_graph ──► Query Neo4j for structured knowledge
           │
           ▼
         retrieve_vector ──► Search Qdrant for documents
           │
           ▼
         combine_context ──► Format retrieved knowledge
           │
           ▼
         generate_response ──► LLM generates answer
           │
           ▼
          END
"""

from langgraph.graph import StateGraph, END
from typing import Literal

from app.AI_AGENTS.agents.advisory.state import AdvisoryState
from app.AI_AGENTS.agents.advisory.nodes import (
    analyze_query,
    retrieve_from_graph,
    retrieve_from_vector,
    combine_context,
    generate_response,
    handle_simple_response
)


def route_by_retrieval_need(state: AdvisoryState) -> Literal["retrieve_graph", "simple_response"]:
    """Route based on whether retrieval is needed."""
    if state.get('needs_retrieval', True):
        return "retrieve_graph"
    return "simple_response"


def create_advisory_graph():
    """
    Create the advisory/RAG agent graph.
    
    This implements hybrid retrieval:
    1. Analyzes query to determine if retrieval needed
    2. Queries knowledge graph for structured data
    3. Searches vector store for documents
    4. Combines and formats context
    5. Generates response with retrieved knowledge
    
    Returns:
        Compiled LangGraph
    """
    
    workflow = StateGraph(AdvisoryState)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ADD NODES
    # ═══════════════════════════════════════════════════════════════════════════
    
    workflow.add_node("analyze_query", analyze_query)
    workflow.add_node("retrieve_graph", retrieve_from_graph)
    workflow.add_node("retrieve_vector", retrieve_from_vector)
    workflow.add_node("combine_context", combine_context)
    workflow.add_node("generate_response", generate_response)
    workflow.add_node("simple_response", handle_simple_response)
    
    # ═══════════════════════════════════════════════════════════════════════════
    # SET ENTRY POINT
    # ═══════════════════════════════════════════════════════════════════════════
    
    workflow.set_entry_point("analyze_query")
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ADD EDGES
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Conditional routing after analysis
    workflow.add_conditional_edges(
        "analyze_query",
        route_by_retrieval_need,
        {
            "retrieve_graph": "retrieve_graph",
            "simple_response": "simple_response"
        }
    )
    
    # Retrieval flow
    workflow.add_edge("retrieve_graph", "retrieve_vector")
    workflow.add_edge("retrieve_vector", "combine_context")
    workflow.add_edge("combine_context", "generate_response")
    
    # Terminal edges
    workflow.add_edge("generate_response", END)
    workflow.add_edge("simple_response", END)
    
    return workflow.compile()


# ═══════════════════════════════════════════════════════════════════════════════
# DEFAULT INSTANCE
# ═══════════════════════════════════════════════════════════════════════════════

advisory_agent = create_advisory_graph()
