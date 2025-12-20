"""
Advisory Agent State
====================
State definitions for the RAG-based advisory agent.
"""

from typing import TypedDict, List, Optional, Dict, Any, Annotated
from langgraph.graph.message import add_messages


class AdvisoryState(TypedDict):
    """
    State for the advisory/RAG agent.
    
    This agent handles general questions using:
    - Knowledge graph queries for structured knowledge
    - Vector search for detailed documents
    - Reranking for optimal results
    """
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INPUT - Conversation
    # ═══════════════════════════════════════════════════════════════════════════
    messages: Annotated[list, add_messages]
    query: str
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INPUT - Context
    # ═══════════════════════════════════════════════════════════════════════════
    user_id: str
    field_context: Optional[Dict[str, Any]]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # PROCESSING - Retrieval results
    # ═══════════════════════════════════════════════════════════════════════════
    graph_results: Optional[Dict[str, Any]]
    vector_results: Optional[List[Dict[str, Any]]]
    combined_context: Optional[str]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # OUTPUT
    # ═══════════════════════════════════════════════════════════════════════════
    response: Optional[str]
    sources_used: List[str]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # CONTROL
    # ═══════════════════════════════════════════════════════════════════════════
    needs_retrieval: bool
    error: Optional[str]
