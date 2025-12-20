"""
Orchestrator Agent State
========================
State definitions for the main routing and coordination agent.
"""

from typing import TypedDict, List, Optional, Dict, Any, Annotated
from langgraph.graph.message import add_messages
from pydantic import BaseModel
from datetime import date
from enum import Enum


class Intent(str, Enum):
    """User intent classification."""
    DIAGNOSTIC = "diagnostic"           # Field health analysis
    TASK_PLANNING = "task_planning"     # Generate/manage tasks
    ADVISORY = "advisory"               # General questions
    TASK_CONFIRMATION = "task_confirmation"  # Confirm/modify proposed tasks
    FIELD_STATUS = "field_status"       # Quick field status check
    GREETING = "greeting"               # Casual greetings/small talk
    UNKNOWN = "unknown"


class TaskStatus(str, Enum):
    """Task lifecycle status."""
    PROPOSED = "proposed"       # AI generated, awaiting confirmation
    CONFIRMED = "confirmed"     # User confirmed
    MODIFIED = "modified"       # User modified
    REJECTED = "rejected"       # User rejected
    COMPLETED = "completed"     # Task done
    SKIPPED = "skipped"         # Task skipped


class TaskPriority(str, Enum):
    """Task priority levels."""
    CRITICAL = "critical"       # Must do immediately
    HIGH = "high"               # Should do within 1-2 days
    MEDIUM = "medium"           # Should do within the planning window
    LOW = "low"                 # Optional / can defer


class TaskCategory(str, Enum):
    """Task categories for farm operations."""
    IRRIGATION = "irrigation"
    FERTILIZATION = "fertilization"
    PEST_MANAGEMENT = "pest_management"
    DISEASE_MANAGEMENT = "disease_management"
    SCOUTING = "scouting"
    HARVEST = "harvest"
    PLANTING = "planting"
    SOIL_MANAGEMENT = "soil_management"
    EQUIPMENT = "equipment"
    MONITORING = "monitoring"
    OTHER = "other"


class ProposedTask(BaseModel):
    """A task proposed by the AI, pending user confirmation."""
    
    id: str
    field_id: str
    field_name: str
    category: TaskCategory
    title: str
    description: str
    detailed_instructions: str
    scheduled_date: date
    time_window: Optional[str] = None  # "morning", "afternoon", "evening", "any"
    estimated_duration_minutes: Optional[int] = None
    priority: TaskPriority
    
    # Linked to diagnosis
    triggered_by_condition: Optional[str] = None
    triggered_by_diagnosis_confidence: Optional[float] = None
    
    # Resource requirements
    resources_needed: List[str] = []
    estimated_cost: Optional[float] = None
    
    # Spatial info
    target_zones: Optional[List[str]] = None
    affected_area_hectares: Optional[float] = None
    
    # Rationale
    rationale: str
    expected_outcome: str
    
    # Status
    status: TaskStatus = TaskStatus.PROPOSED


class DiagnosisResult(BaseModel):
    """Result from diagnostic agent."""
    
    field_id: str
    field_name: str
    stress_condition_id: Optional[str] = None
    stress_name: Optional[str] = None
    confidence: float
    severity: str  # "healthy", "mild", "moderate", "severe", "critical"
    matching_evidence: List[str] = []
    recommended_actions: List[str] = []
    index_summary: Dict[str, float] = {}


class OrchestratorState(TypedDict):
    """
    Main state for the orchestrator agent.
    
    This state flows through the entire orchestration workflow,
    accumulating context from various agents and services.
    """
    
    # Conversation history (uses LangGraph's message accumulator)
    messages: Annotated[list, add_messages]
    
    # User context
    user_id: str
    farm_id: Optional[str]
    selected_field_ids: Optional[List[str]]
    
    # Intent routing
    current_intent: Optional[Intent]
    intent_confidence: float
    
    # Task planning context
    planning_horizon_days: Optional[int]  # 3, 7, or 14 days
    proposed_tasks: List[ProposedTask]
    tasks_pending_confirmation: bool
    
    # Diagnostic context
    diagnoses: List[Dict[str, Any]]
    
    # Retrieved knowledge
    retrieved_context: Optional[str]
    graph_context: Optional[Dict[str, Any]]
    
    # Weather context
    weather_forecast: Optional[Dict[str, Any]]
    
    # Response
    response: Optional[str]
    
    # Control flow
    needs_clarification: bool
    clarification_question: Optional[str]
    awaiting_user_input: bool
    workflow_complete: bool
    error: Optional[str]
