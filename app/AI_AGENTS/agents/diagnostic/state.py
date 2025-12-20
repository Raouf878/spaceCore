from typing import TypedDict, List, Optional, Dict, Any, Annotated


class IndexObservation(TypedDict):
    index_id: str
    value: float
    previous_value: Optional[float]
    days_since_previous: Optional[int]


class ClassifiedIndex(TypedDict):
    value: float
    status: str
    trend: str
    deviation: float


class ClassifiedStress(TypedDict):
    index_id: str
    status: str
    severity: str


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


class DiagnosticState(TypedDict, total=False):
    """State for the diagnostic agent workflow."""
    # Input fields
    field_id: str
    field_name: str
    crop_id: str
    growth_stage_id: str
    region_id: str
    index_observations: Dict[str, IndexObservation]
    
    # Processing fields
    threshold_profile: Optional[Dict[str, Any]]
    classified_indices: Dict[str, ClassifiedIndex]
    candidate_conditions: List[DiagnosticCandidate]
    scored_candidates: List[DiagnosticCandidate]
    diagnoses: List[DiagnosticCandidate]
    interventions: List[InterventionRecommendation]
    primary_diagnosis: Optional[DiagnosticCandidate]
    overall_severity: str
    
    # Output fields
    summary_text: str
    detailed_analysis: str
    error: Optional[str]