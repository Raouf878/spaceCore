from typing import Dict, Any, List
import json
import logging

from app.AI_AGENTS.agents.diagnostic.state import (
    DiagnosticState,
    ClassifiedIndex,
    ClassifiedStress,
    DiagnosticCandidate,
    InterventionRecommendation,
)
from app.AI_AGENTS.graph_db.client import neo4j_client
from app.AI_AGENTS.core.llm import get_analysis_llm

logger = logging.getLogger(__name__)
llm=get_analysis_llm()

async def load_threshold_profiles(state:DiagnosticState)->Dict[str,Any]:

    crop_id = state.get('crop_id')
    growth_stage_id = state.get('growth_stage_id')
    region_id = state.get('region_id')

    logger.info(f"[DIAG] load_threshold_profiles: crop={crop_id}, stage={growth_stage_id}, region={region_id}")

    # Return empty profile if required fields are missing
    if not crop_id or not growth_stage_id:
        logger.warning("[DIAG] Missing crop_id or growth_stage_id, returning None")
        return {"threshold_profile": None}

    query = """
    MATCH(t:ThresholdProfile)
    WHERE t.crop_id CONTAINS $crop
        AND t.growth_stage_id CONTAINS $growth_stage
        AND t.region_id CONTAINS $region
    RETURN t.thresholds AS thresholds,
        t.expected_trajectory AS expected_trajectory,
        t.calibration_source AS source,
        t.confidence_level as confidence
    LIMIT 1
    """
    result = await neo4j_client.execute_query(query, {
        "crop": crop_id,
        "growth_stage": growth_stage_id,
        "region": region_id
    })
    logger.info(f"[DIAG] ThresholdProfile query result: {result}")
    if result:
        thresholds = json.loads(result[0].get("thresholds", "{}"))
        logger.info(f"[DIAG] Loaded thresholds: {list(thresholds.keys())}")
        return {
            "threshold_profile": {
                "thresholds": thresholds,
                "trajectory": json.loads(result[0].get("expected_trajectory", "{}")),
                "source": result[0].get("source"),
                "confidence": result[0].get("confidence")
            }}
    fallback_query = """
    MATCH (t:ThresholdProfile)
    WHERE t.crop_id CONTAINS $crop
        AND t.growth_stage_id CONTAINS $growth_stage
    RETURN t.thresholds AS thresholds,
        t.expected_trajectory AS expected_trajectory
    LIMIT 1
    """
    logger.info(f"[DIAG] Trying fallback query without region...")
    fallback_result = await neo4j_client.execute_query(fallback_query, {
        "crop": crop_id,
        "growth_stage": growth_stage_id,
    })
    logger.info(f"[DIAG] Fallback query result: {fallback_result}")
    if fallback_result:
        thresholds = json.loads(fallback_result[0].get("thresholds", "{}"))
        logger.info(f"[DIAG] Loaded fallback thresholds: {list(thresholds.keys())}")
        return {
            "threshold_profile": {
                "thresholds": thresholds,
                "trajectory": json.loads(fallback_result[0].get("expected_trajectory", "{}")),
                "source": "fallback",
                "confidence": "low",
            }}
    logger.warning("[DIAG] No ThresholdProfile found!")
    return {"threshold_profile": None}


async def classify_indices(state: DiagnosticState) -> Dict[str, Any]:
    """
    Classify each index relative to thresholds.

    For each index, determines:
    - Status: normal, low, stress_low, critical_low, high, etc.
    - Trend: stable, rising, declining, etc.
    - Deviation: how far from optimal range
    """
    observations = state.get('index_observations', {})
    threshold_profile = state.get('threshold_profile')
    thresholds = threshold_profile.get('thresholds', {}) if threshold_profile else {}

    logger.info(f"[DIAG] classify_indices: {len(observations)} observations, {len(thresholds)} thresholds")
    logger.info(f"[DIAG] Available thresholds for: {list(thresholds.keys())}")
    logger.info(f"[DIAG] Observations: {list(observations.keys())}")

    classified: Dict[str, ClassifiedIndex] = {}

    # Return empty classification if no observations
    if not observations:
        logger.warning("[DIAG] No observations to classify!")
        return {"classified_indices": classified}
    
    for idx_id, obs in observations.items():
        value = obs['value']
        previous = obs.get('previous_value')
        days = obs.get('days_since_previous', 5)

        # Ensure days is an integer, not a timedelta
        if hasattr(days, 'days'):
            days = days.days
        elif not isinstance(days, (int, float)):
            days = 5

        classification: ClassifiedIndex = {
            "value": value,
            "status": "normal",
            "trend": "stable",
            "deviation": 0.0
        }
        
        # Classify against thresholds if available
        if idx_id in thresholds:
            thresh = thresholds[idx_id]
            optimal_min = thresh.get('optimal_min', 0)
            optimal_max = thresh.get('optimal_max', 1)
            stress_min = thresh.get('stress_min', optimal_min * 0.8)
            stress_max = thresh.get('stress_max', optimal_max * 1.2)
            critical_below = thresh.get('critical_below', stress_min * 0.7)
            critical_above = thresh.get('critical_above')
            
            # Determine status
            if value < critical_below:
                classification['status'] = 'critical_low'
                classification['deviation'] = (critical_below - value) / max(abs(critical_below), 0.01)
            elif value < stress_min:
                classification['status'] = 'stress_low'
                classification['deviation'] = (stress_min - value) / max(abs(stress_min), 0.01)
            elif value < optimal_min:
                classification['status'] = 'low'
                classification['deviation'] = (optimal_min - value) / max(abs(optimal_min), 0.01)
            elif critical_above and value > critical_above:
                classification['status'] = 'critical_high'
                classification['deviation'] = (value - critical_above) / max(abs(critical_above), 0.01)
            elif value > stress_max:
                classification['status'] = 'stress_high'
                classification['deviation'] = (value - stress_max) / max(abs(stress_max), 0.01)
            elif value > optimal_max:
                classification['status'] = 'high'
                classification['deviation'] = (value - optimal_max) / max(abs(optimal_max), 0.01)
            else:
                classification['status'] = 'normal'
                classification['deviation'] = 0.0
        
        # Classify trend
        if previous is not None and days and days > 0:
            daily_change = (value - previous) / days
            
            if daily_change < -0.02:
                classification['trend'] = 'declining_rapid'
            elif daily_change < -0.008:
                classification['trend'] = 'declining'
            elif daily_change > 0.02:
                classification['trend'] = 'rising_rapid'
            elif daily_change > 0.008:
                classification['trend'] = 'rising'
            else:
                classification['trend'] = 'stable'
        
        classified[idx_id] = classification

    # Log classification results
    for idx_id, cls in classified.items():
        logger.info(f"[DIAG] Classified {idx_id}: value={cls['value']:.3f}, status={cls['status']}, trend={cls['trend']}")

    return {"classified_indices": classified}


async def get_candidate_conditions(state: DiagnosticState) -> Dict[str, Any]:
    """
    Get candidate stress conditions from knowledge graph.

    Queries the graph for stress conditions that:
    - Affect the current crop
    - Have signatures matching observed patterns
    """
    classified = state.get('classified_indices', {})
    crop_id = state.get('crop_id')

    # Find indices that are not normal
    abnormal_indices = [
        idx_id for idx_id, cls in classified.items()
        if cls['status'] != 'normal' or cls['trend'] in ['declining', 'declining_rapid']
    ]

    logger.info(f"[DIAG] get_candidate_conditions: abnormal_indices = {abnormal_indices}")

    if not abnormal_indices:
        logger.info("[DIAG] No abnormal indices found, returning empty candidates")
        return {"candidate_conditions": []}
    
    # Query knowledge graph for stress conditions
    # Note: Removed crops_affected filter as StressCondition nodes don't have this property
    query = """
    MATCH (s:StressCondition)-[:INDICATED_BY]->(sig:IndexSignature)
    RETURN s.id as id,
           s.name as name,
           s.category as category,
           s.description as description,
           s.physiological_basis as basis,
           sig.id as signature_id,
           sig.index_conditions as index_conditions,
           sig.min_conditions_for_match as min_match,
           sig.confidence_threshold as confidence_threshold,
           sig.differentiating_indices as diff_indices,
           sig.confounding_conditions as confounders
    """

    logger.info(f"[DIAG] Querying for stress condition candidates...")
    results = await neo4j_client.execute_query(query, {"crop": crop_id})
    logger.info(f"[DIAG] Query returned {len(results) if results else 0} results")

    candidates = []
    for r in results:
        logger.info(f"[DIAG] Found candidate: {r.get('id')} - {r.get('name')}")
        candidates.append({
            "stress_condition_id": r['id'],
            "stress_name": r['name'],
            "category": r['category'],
            "description": r['description'],
            "basis": r.get('basis'),
            "signature_id": r['signature_id'],
            "index_conditions": json.loads(r.get('index_conditions', '[]')),
            "min_conditions_for_match": r.get('min_match', 2),
            "confidence_threshold": r.get('confidence_threshold', 0.6),
            "differentiating_indices": r.get('diff_indices', []),
            "confounders": r.get('confounders', [])
        })

    logger.info(f"[DIAG] Total candidates: {len(candidates)}")
    return {"candidate_conditions": candidates}


async def score_candidates(state: DiagnosticState) -> Dict[str, Any]:
    """
    Score each candidate condition against observations.
    
    Implements multi-index signature matching:
    - Each condition has expected index patterns
    - Score based on how many patterns match
    - Weight by index importance and required flags
    """
    candidates = state.get('candidate_conditions', [])
    classified = state.get('classified_indices', {})
    
    scored: List[DiagnosticCandidate] = []
    
    for candidate in candidates:
        index_conditions = candidate.get('index_conditions', [])
        min_match = candidate.get('min_conditions_for_match', 2)
        
        total_weight = 0
        matched_weight = 0
        matched_evidence = []
        required_missing = False
        
        for condition in index_conditions:
            idx_id = condition.get('index_id')
            expected_direction = condition.get('direction')
            weight = condition.get('weight', 1.0)
            required = condition.get('required', False)
            
            total_weight += weight
            
            if idx_id not in classified:
                if required:
                    required_missing = True
                    break
                continue
            
            cls = classified[idx_id]
            match = False
            
            # Check if observation matches expected direction
            if expected_direction == 'low':
                match = cls['status'] in ['low', 'stress_low', 'critical_low']
            elif expected_direction == 'high':
                match = cls['status'] in ['high', 'stress_high', 'critical_high']
            elif expected_direction == 'declining':
                match = cls['trend'] in ['declining', 'declining_rapid']
            elif expected_direction == 'rising':
                match = cls['trend'] in ['rising', 'rising_rapid']
            elif expected_direction == 'stable':
                match = cls['trend'] == 'stable' and cls['status'] == 'normal'
            
            if match:
                matched_weight += weight
                matched_evidence.append(
                    f"{idx_id.upper()}: {cls['value']:.3f} ({cls['status']}, {cls['trend']})"
                )
            elif required:
                required_missing = True
                break
        
        if required_missing:
            continue
        
        # Calculate confidence
        if total_weight > 0:
            confidence = matched_weight / total_weight
        else:
            confidence = 0.0
        
        # Penalize if below minimum matches
        if len(matched_evidence) < min_match:
            confidence *= 0.5
        
        # Only include if above threshold
        if confidence >= candidate.get('confidence_threshold', 0.5) * 0.8:
            # Determine severity
            max_deviation = max([
                classified[cond['index_id']].get('deviation', 0)
                for cond in index_conditions
                if cond['index_id'] in classified
            ], default=0)
            
            if max_deviation > 0.5 or any(
                classified.get(c['index_id'], {}).get('status', '').startswith('critical')
                for c in index_conditions if c['index_id'] in classified
            ):
                severity = 'critical'
            elif max_deviation > 0.3:
                severity = 'severe'
            elif max_deviation > 0.15:
                severity = 'moderate'
            else:
                severity = 'mild'
            
            scored.append({
                "stress_condition_id": candidate['stress_condition_id'],
                "stress_name": candidate['stress_name'],
                "category": candidate['category'],
                "severity": severity,
                "confidence": round(confidence, 3),
                "matching_evidence": matched_evidence,
                "differentiating_indices": candidate.get('differentiating_indices', [])
            })
    
    # Sort by confidence
    scored.sort(key=lambda x: x['confidence'], reverse=True)
    
    return {"scored_candidates": scored}


async def resolve_diagnoses(state: DiagnosticState) -> Dict[str, Any]:
    """
    Resolve final diagnoses, handling confounders.
    
    Takes scored candidates and:
    - Removes duplicates within same category
    - Limits to top 3 diagnoses
    - Determines overall severity
    """
    scored = state.get('scored_candidates', [])
    
    if not scored:
        return {
            "diagnoses": [],
            "primary_diagnosis": None,
            "overall_severity": "healthy"
        }
    
    # Take top candidates, avoiding duplicates in same category
    final_diagnoses = []
    seen_categories = set()
    
    for candidate in scored:
        category = candidate['category']
        
        # Allow multiple from same category only if both high confidence
        if category in seen_categories and candidate['confidence'] < 0.75:
            continue
        
        final_diagnoses.append(candidate)
        seen_categories.add(category)
        
        if len(final_diagnoses) >= 3:
            break
    
    primary = final_diagnoses[0] if final_diagnoses else None
    
    # Overall severity is the worst among diagnoses
    severity_order = ['healthy', 'mild', 'moderate', 'severe', 'critical']
    overall = max(
        [d['severity'] for d in final_diagnoses],
        key=lambda s: severity_order.index(s) if s in severity_order else 0,
        default='healthy'
    )
    
    return {
        "diagnoses": final_diagnoses,
        "primary_diagnosis": primary,
        "overall_severity": overall
    }


async def get_interventions(state: DiagnosticState) -> Dict[str, Any]:
    """
    Get recommended interventions from knowledge graph.
    
    For each diagnosis, retrieves applicable interventions
    filtered by region and growth stage.
    """
    diagnoses = state.get('diagnoses', [])
    region_id = state['region_id']
    growth_stage_id = state['growth_stage_id']
    
    if not diagnoses:
        return {"interventions": []}
    
    all_interventions: List[InterventionRecommendation] = []
    
    for diagnosis in diagnoses:
        stress_id = diagnosis['stress_condition_id']
        
        query = """
        MATCH (s:StressCondition {id: $stress_id})-[r:TREATED_BY]->(p:InterventionProtocol)
        WHERE $region IN p.applicable_regions
        RETURN p.id as id,
               p.name as name,
               p.type as type,
               p.rate as rate,
               p.timing as timing,
               p.application_method as method,
               p.contraindications as contraindications,
               p.expected_index_response as expected_response,
               p.region_specific_notes as region_notes,
               p.precautions as precautions,
               r.priority as priority
        ORDER BY r.priority ASC
        LIMIT 3
        """
        
        results = await neo4j_client.execute_query(query, {
            "stress_id": stress_id,
            "region": region_id
        })
        
        for r in results:
            region_notes = json.loads(r.get('region_notes', '{}'))
            
            all_interventions.append({
                "id": r['id'],
                "name": r['name'],
                "type": r['type'],
                "priority": r.get('priority', 99),
                "rate": r.get('rate'),
                "timing": r.get('timing', 'As soon as possible'),
                "method": r.get('method', 'Standard application'),
                "rationale": f"Recommended for {diagnosis['stress_name']}",
                "region_specific_advice": region_notes.get(region_id, '')
            })
    
    # Sort by priority and deduplicate
    seen_ids = set()
    unique_interventions = []
    for intervention in sorted(all_interventions, key=lambda x: x['priority']):
        if intervention['id'] not in seen_ids:
            unique_interventions.append(intervention)
            seen_ids.add(intervention['id'])
    
    return {"interventions": unique_interventions[:5]}


async def generate_summary(state: DiagnosticState) -> Dict[str, Any]:
    """
    Generate human-readable summary using LLM.
    
    Creates:
    - summary_text: Short text for dashboard card
    - detailed_analysis: Longer explanation for detail view
    """
    field_name = state['field_name']
    crop_id = state['crop_id']
    growth_stage_id = state['growth_stage_id']
    diagnoses = state.get('diagnoses', [])
    overall_severity = state.get('overall_severity', 'healthy')
    classified = state.get('classified_indices', {})
    interventions = state.get('interventions', [])
    
    if overall_severity == 'healthy':
        summary = f"{field_name} is healthy. All vegetation indices are within optimal ranges for {crop_id} at {growth_stage_id} stage."
        detailed = summary + " Continue regular monitoring."
        return {
            "summary_text": summary,
            "detailed_analysis": detailed
        }
    
    # Build prompt for LLM
    prompt = f"""You are an expert agronomist AI assistant. Generate a diagnostic summary for a farmer.

Field: {field_name}
Crop: {crop_id}
Growth Stage: {growth_stage_id}
Overall Status: {overall_severity.upper()}

Detected Issues:
{json.dumps(diagnoses, indent=2)}

Index Values:
{json.dumps({k: {"value": v["value"], "status": v["status"], "trend": v["trend"]} for k, v in classified.items()}, indent=2)}

Recommended Interventions:
{json.dumps([{"name": i["name"], "timing": i["timing"]} for i in interventions], indent=2)}

When diagnosing, be thorough and explain your reasoning freely. Don't just state what is wrong — explain WHY it is likely happening, what the probable underlying causes are (e.g. soil conditions, weather patterns, nutrient deficiency, pest pressure, irrigation issues), and how the observed index values support your conclusion. Connect the dots between the data and the diagnosis so the farmer understands the story behind the numbers. If there is uncertainty or multiple possible explanations, mention them openly with your best assessment of which is most likely and why.

Generate two outputs:
1. SUMMARY (2-3 sentences for dashboard card — mention the key issue and the likely cause)
2. DETAILED (A thorough explanation that covers: what the data shows, why this is likely happening, how confident you are, what the farmer should watch for, and what actions to take. Be conversational and informative — the farmer should walk away understanding the situation, not just receiving a verdict.)

Format:
SUMMARY: [text]
DETAILED: [text]
"""

    response = await llm.ainvoke([{"role": "user", "content": prompt}])
    content = response.content
    
    # Parse response
    summary = ""
    detailed = ""
    
    if "SUMMARY:" in content:
        parts = content.split("DETAILED:")
        summary = parts[0].replace("SUMMARY:", "").strip()
        if len(parts) > 1:
            detailed = parts[1].strip()
    else:
        summary = content[:200]
        detailed = content
    
    return {
        "summary_text": summary,
        "detailed_analysis": detailed
    }

         
     
   