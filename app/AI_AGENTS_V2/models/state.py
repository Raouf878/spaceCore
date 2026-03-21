"""
Agent State Definitions
=======================
State models for the ReAct agent system.
"""

from typing import TypedDict, List, Optional, Dict, Any, Annotated
from enum import Enum
import operator


class Intent(str, Enum):
    DIAGNOSTIC = "diagnostic"
    CHAT = "chat"
    GREETING = "greeting"
    UNKNOWN = "unknown"


class Severity(str, Enum):
    HEALTHY = "healthy"
    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"
    CRITICAL = "critical"


# ── Diagnostic models ────────────────────────────────────────────────────

class IndexObservation(TypedDict):
    value: float
    previous_value: Optional[float]
    days_since_previous: Optional[int]


class ClassifiedIndex(TypedDict):
    value: float
    status: str       # normal | low | stress_low | critical_low | high | stress_high | critical_high
    trend: str        # stable | declining | declining_rapid | rising | rising_rapid
    deviation: float


class DiagnosisResult(TypedDict):
    stress_condition_id: str
    stress_name: str
    category: str
    severity: str
    confidence: float
    matching_evidence: List[str]


class InterventionResult(TypedDict):
    id: str
    name: str
    type: str
    priority: int
    rate: Optional[str]
    timing: str
    method: str
    rationale: str
    region_specific_advice: str


# ── Scratchpad entry ─────────────────────────────────────────────────────

class ThoughtEntry(TypedDict):
    step: int
    thought: str
    action: Optional[str]
    observation: Optional[str]


# ── Main orchestrator state ──────────────────────────────────────────────

class AgentState(TypedDict, total=False):
    """
    Unified state for the V2 orchestrator agent.

    The agent freely reads and writes this state as it thinks.
    Less rigid than V1 — the agent decides what to populate.
    """
    # ── Conversation ─────────────────────────────────────────────────
    messages: Annotated[List[Dict[str, Any]], operator.add]
    user_id: str
    thread_id: str
    channel: str

    # ── Intent ───────────────────────────────────────────────────────
    intent: str
    intent_confidence: float

    # ── Farm context ─────────────────────────────────────────────────
    farm_id: Optional[str]
    farmer_profile: Optional[Dict[str, Any]]  # loaded at session start

    # ── Skills ───────────────────────────────────────────────────────
    active_skills: List[str]         # loaded skill names
    skill_content: str               # concatenated skill text for system prompt

    # ── Diagnosis ────────────────────────────────────────────────────
    index_observations: Optional[Dict[str, IndexObservation]]
    classified_indices: Optional[Dict[str, ClassifiedIndex]]
    diagnoses: Optional[List[DiagnosisResult]]
    interventions: Optional[List[InterventionResult]]
    overall_severity: Optional[str]

    # ── Weather ──────────────────────────────────────────────────────
    weather_forecast: Optional[Dict[str, Any]]
    weather_analysis: Optional[Dict[str, Any]]

    # ── Agent reasoning ──────────────────────────────────────────────
    scratchpad: List[ThoughtEntry]   # agent's thinking trace
    iteration: int                   # current ReAct loop iteration
    subagent_depth: int              # nesting depth (prevent infinite spawn)

    # ── Output ───────────────────────────────────────────────────────
    response: Optional[str]
    workflow_complete: bool
    error: Optional[str]
