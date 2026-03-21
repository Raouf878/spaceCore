"""
Message Models
==============
Pydantic models for API request/response.
"""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """Incoming chat request from any channel."""
    message: str
    user_id: str
    farm_id: Optional[str] = None
    thread_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    # User-defined skill to inject (future)
    custom_skill: Optional[str] = None


class DiagnosisDetail(BaseModel):
    """Single diagnosis in the response."""
    condition: str
    category: str
    severity: str
    confidence: float
    evidence: List[str] = Field(default_factory=list)


class InterventionDetail(BaseModel):
    """Single intervention in the response."""
    name: str
    type: str
    priority: int = 99
    rate: Optional[str] = None
    timing: str = ""
    method: str = ""
    rationale: str = ""


class ChatResponse(BaseModel):
    """Chat response back to the caller."""
    response: str
    intent: str = "unknown"
    thread_id: str
    diagnoses: List[DiagnosisDetail] = Field(default_factory=list)
    interventions: List[InterventionDetail] = Field(default_factory=list)
    overall_severity: Optional[str] = None
    weather_summary: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class DiagnoseRequest(BaseModel):
    """Direct diagnostic request."""
    farm_id: str
    user_id: str


class DiagnoseResponse(BaseModel):
    """Direct diagnostic response."""
    results: List[Dict[str, Any]] = Field(default_factory=list)
    summary: str = ""
    overall_severity: str = "unknown"
