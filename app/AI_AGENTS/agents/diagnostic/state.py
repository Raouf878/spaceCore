from typing import TypedDict, List, Optional, Dict, Any, Annotated


class IndexObservation(TypedDict):
    index_id: str
    value: float
    previous_value: Optional[float]
    days_since_previous: Optional[int]


class ClassifieIndex(TypedDict):
    value: float
    status: str
    trend: str
    deviation: float

class DiagnosticCandidate(TypedDict):
    stress_condition_id: str
    stress_name: str
    category: str
    severity: str
    confidence: float
    matching_evidence: List[str]

class InterventionRecommendation(TypedDict):
    id: str
    name: str
    type: str
    priotity: str
    rate: Optional[str]
    timing: str
    method: str
    rationale: str
    region_specific_advice: str
   