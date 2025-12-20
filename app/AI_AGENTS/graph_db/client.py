"""
Neo4j Knowledge Graph Client
============================
Rich query methods for the agricultural ontology.

Supports:
- Probabilistic diagnosis via graph traversal
- Differential diagnosis
- Contextual thresholds (crop × stage × region × soil)
- Intervention recommendations with conflict detection
- Temporal reasoning (stress progression)
"""

from typing import Dict, Any, List, Optional
from neo4j import AsyncGraphDatabase
import json

from app.config.config import get_settings

settings = get_settings()


class Neo4jClient:
    """Async Neo4j client with agricultural domain queries."""
    
    def __init__(self):
        self.driver = None
    
    async def connect(self):
        """Initialize the driver."""
        if not self.driver:
            self.driver = AsyncGraphDatabase.driver(
                settings.neo4j_uri,
                auth=(settings.neo4j_user, settings.neo4j_password)
            )
    
    async def close(self):
        """Close the driver."""
        if self.driver:
            await self.driver.close()
            self.driver = None
    
    async def verify_connection(self) -> bool:
        """Test the connection."""
        await self.connect()
        async with self.driver.session() as session:
            result = await session.run("RETURN 1 as n")
            record = await result.single()
            return record["n"] == 1
    
    async def execute_query(self, query: str, params: Dict = None) -> List[Dict]:
        """Execute a read query."""
        await self.connect()
        async with self.driver.session() as session:
            result = await session.run(query, params or {})
            return [dict(record) for record in await result.data()]
    
    async def execute_write(self, query: str, params: Dict = None) -> None:
        """Execute a write query."""
        await self.connect()
        async with self.driver.session() as session:
            await session.run(query, params or {})
    
    # ═══════════════════════════════════════════════════════════════════════
    # CONTEXTUAL THRESHOLDS
    # ═══════════════════════════════════════════════════════════════════════
    
    async def get_contextual_thresholds(
        self,
        crop_id: str,
        growth_stage_id: str,
        region_id: str,
        variety_id: Optional[str] = None,
        soil_type_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Get index thresholds for specific context.
        
        Considers: crop, growth stage, region, variety (optional), soil (optional)
        Returns thresholds with confidence and adjustment factors.
        """
        query = """
        // Get base thresholds for crop × stage × region
        MATCH (idx:VegetationIndex)-[range:HAS_EXPECTED_RANGE]->(stage:GrowthStage {id: $stage_id})
        MATCH (range)-[:FOR_CROP]->(:Crop {id: $crop_id})
        MATCH (range)-[:IN_REGION]->(:Region {id: $region_id})
        
        // Optional: Get variety-specific adjustments
        OPTIONAL MATCH (variety:Variety {id: $variety_id})
        
        // Optional: Get soil-type modifiers
        OPTIONAL MATCH (soil:SoilType {id: $soil_id})-[soil_mod:MODIFIES_INDEX]->(idx)
        
        RETURN idx.id as index_id,
               idx.name as index_name,
               range.optimal_min as optimal_min,
               range.optimal_max as optimal_max,
               range.stress_threshold_low as stress_low,
               range.stress_threshold_high as stress_high,
               range.critical_threshold_low as critical_low,
               range.critical_threshold_high as critical_high,
               range.confidence as threshold_confidence,
               range.source as calibration_source,
               variety.typical_ndvi_max as variety_baseline,
               soil_mod.adjustment_factor as soil_adjustment
        """
        
        results = await self.execute_query(query, {
            "crop_id": crop_id,
            "stage_id": growth_stage_id,
            "region_id": region_id,
            "variety_id": variety_id,
            "soil_id": soil_type_id
        })
        
        thresholds = {}
        for r in results:
            idx_id = r["index_id"]
            thresholds[idx_id] = {
                "name": r["index_name"],
                "optimal_min": r["optimal_min"],
                "optimal_max": r["optimal_max"],
                "stress_low": r["stress_low"],
                "stress_high": r.get("stress_high"),
                "critical_low": r["critical_low"],
                "critical_high": r.get("critical_high"),
                "confidence": r.get("threshold_confidence", 0.8),
                "source": r.get("calibration_source"),
                "soil_adjustment": r.get("soil_adjustment", 1.0)
            }
        
        return thresholds
    
    async def get_expected_trajectory(
        self,
        crop_id: str,
        growth_stage_id: str
    ) -> Dict[str, Any]:
        """
        Get expected index trajectory for current growth stage.
        
        Returns expected direction and rate of change for each index.
        """
        query = """
        MATCH (current:GrowthStage {id: $stage_id})
        MATCH (current)-[trans:TRANSITIONS_TO]->(next:GrowthStage)
        RETURN trans.expected_trajectory as trajectory,
               trans.typical_duration_days as duration_days,
               next.name as next_stage
        LIMIT 1
        """
        
        results = await self.execute_query(query, {
            "stage_id": growth_stage_id
        })
        
        if results:
            r = results[0]
            trajectory = r.get("trajectory")
            if isinstance(trajectory, str):
                trajectory = json.loads(trajectory)
            return {
                "trajectory": trajectory or {},
                "duration_days": r.get("duration_days"),
                "next_stage": r.get("next_stage")
            }
        
        return {"trajectory": {}, "duration_days": None, "next_stage": None}
    
    # ═══════════════════════════════════════════════════════════════════════
    # PROBABILISTIC DIAGNOSIS
    # ═══════════════════════════════════════════════════════════════════════
    
    async def get_conditions_for_pattern(
        self,
        pattern_id: str
    ) -> List[Dict[str, Any]]:
        """
        Get stress conditions suggested by an anomaly pattern.
        
        Returns conditions with Bayesian probability scores.
        """
        query = """
        MATCH (pattern:AnomalyPattern {id: $pattern_id})
        MATCH (pattern)-[suggests:SUGGESTS]->(condition:StressCondition)
        
        RETURN condition.id as condition_id,
               condition.name as condition_name,
               condition.category as category,
               condition.severity_level as severity,
               suggests.probability as probability,
               suggests.prior_probability as prior,
               suggests.likelihood_ratio as likelihood_ratio,
               suggests.strengthened_by as strengthened_by,
               suggests.weakened_by as weakened_by
        ORDER BY suggests.probability DESC
        """
        
        results = await self.execute_query(query, {"pattern_id": pattern_id})
        return results
    
    async def get_index_responses(
        self,
        condition_id: str
    ) -> List[Dict[str, Any]]:
        """
        Get expected index responses for a stress condition.
        
        Returns how each vegetation index responds to the condition.
        """
        query = """
        MATCH (idx:VegetationIndex)-[responds:RESPONDS_TO]->(condition:StressCondition {id: $condition_id})
        
        RETURN idx.id as index_id,
               idx.name as index_name,
               responds.response_type as response_type,
               responds.response_timing as timing,
               responds.lag_days as lag_days,
               responds.expected_change as expected_change,
               responds.specificity as specificity,
               responds.sensitivity as sensitivity,
               responds.similar_response_from as confounders
        ORDER BY responds.sensitivity DESC
        """
        
        results = await self.execute_query(query, {"condition_id": condition_id})
        
        # Parse JSON fields
        for r in results:
            if isinstance(r.get("expected_change"), str):
                r["expected_change"] = json.loads(r["expected_change"])
            if isinstance(r.get("lag_days"), str):
                r["lag_days"] = json.loads(r["lag_days"])
        
        return results
    
    async def match_anomaly_patterns(
        self,
        index_behaviors: Dict[str, Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Find anomaly patterns matching observed index behaviors.
        
        Args:
            index_behaviors: Dict of {index_id: {behavior: "declining", rate: 0.03, ...}}
        
        Returns matching patterns with match scores.
        """
        # Build dynamic query based on observed behaviors
        conditions = []
        params = {}
        
        for i, (idx_id, behavior) in enumerate(index_behaviors.items()):
            param_key = f"idx_{i}"
            behavior_key = f"behavior_{i}"
            params[param_key] = idx_id
            params[behavior_key] = behavior.get("behavior", "unknown")
            
            conditions.append(f"""
                (pattern)-[:REQUIRES_INDEX_BEHAVIOR {{behavior: ${behavior_key}}}]->(:VegetationIndex {{id: ${param_key}}})
            """)
        
        if not conditions:
            return []
        
        query = f"""
        MATCH (pattern:AnomalyPattern)
        WHERE {" AND ".join(conditions)}
        
        // Get what conditions this pattern suggests
        MATCH (pattern)-[suggests:SUGGESTS]->(condition:StressCondition)
        
        RETURN pattern.id as pattern_id,
               pattern.name as pattern_name,
               pattern.differentiating_power as diff_power,
               collect({{
                   condition_id: condition.id,
                   condition_name: condition.name,
                   probability: suggests.probability
               }}) as suggested_conditions
        ORDER BY pattern.differentiating_power DESC
        """
        
        return await self.execute_query(query, params)
    
    # ═══════════════════════════════════════════════════════════════════════
    # DIFFERENTIAL DIAGNOSIS
    # ═══════════════════════════════════════════════════════════════════════
    
    async def get_differential_diagnosis(
        self,
        condition_id: str
    ) -> List[Dict[str, Any]]:
        """
        Get conditions commonly confused with this one.
        
        Returns confusable conditions with differentiating criteria.
        """
        query = """
        MATCH (condition:StressCondition {id: $condition_id})
        MATCH (condition)-[confused:CONFUSED_WITH]->(other:StressCondition)
        
        RETURN other.id as condition_id,
               other.name as condition_name,
               other.category as category,
               confused.confusion_frequency as frequency,
               confused.shared_symptoms as shared_symptoms,
               confused.shared_index_patterns as shared_patterns,
               confused.key_differentiators as differentiators,
               confused.misdiagnosis_consequence as consequence
        ORDER BY confused.confusion_frequency DESC
        """
        
        results = await self.execute_query(query, {"condition_id": condition_id})
        
        for r in results:
            if isinstance(r.get("key_differentiators"), str):
                r["key_differentiators"] = json.loads(r["key_differentiators"])
        
        return results
    
    async def get_co_occurring_conditions(
        self,
        condition_id: str,
        min_frequency: float = 0.2
    ) -> List[Dict[str, Any]]:
        """
        Get conditions that often co-occur with this one.
        
        Important for: "If you found X, also check for Y"
        """
        query = """
        MATCH (condition:StressCondition {id: $condition_id})
        MATCH (condition)-[co:CO_OCCURS_WITH]->(other:StressCondition)
        WHERE co.frequency >= $min_freq
        
        RETURN other.id as condition_id,
               other.name as condition_name,
               co.frequency as frequency,
               co.relationship as relationship,
               co.mechanism as mechanism,
               co.diagnostic_implication as implication
        ORDER BY co.frequency DESC
        """
        
        return await self.execute_query(query, {
            "condition_id": condition_id,
            "min_freq": min_frequency
        })
    
    # ═══════════════════════════════════════════════════════════════════════
    # TEMPORAL REASONING - STRESS PROGRESSION
    # ═══════════════════════════════════════════════════════════════════════
    
    async def get_stress_progression(
        self,
        condition_id: str,
        max_steps: int = 3
    ) -> Dict[str, Any]:
        """
        Get stress progression chain: what happens if untreated?
        
        Returns progression path with timelines and yield impact.
        """
        query = """
        MATCH path = (start:StressCondition {id: $condition_id})
                     -[:PROGRESSES_TO*1..$max_steps]->(worse:StressCondition)
        
        WITH path, 
             [n in nodes(path) | n.name] as stages,
             [n in nodes(path) | n.severity_level] as severities,
             [n in nodes(path) | n.yield_impact_percent] as yield_impacts,
             [r in relationships(path) | r.typical_days] as timelines,
             [r in relationships(path) | r.intervention_window_days] as windows
        
        RETURN stages,
               severities,
               yield_impacts,
               timelines,
               windows
        ORDER BY length(path) DESC
        LIMIT 1
        """
        
        results = await self.execute_query(query, {
            "condition_id": condition_id,
            "max_steps": max_steps
        })
        
        if results:
            r = results[0]
            return {
                "progression_stages": r["stages"],
                "severity_levels": r["severities"],
                "cumulative_yield_impact": r["yield_impacts"],
                "days_between_stages": r["timelines"],
                "intervention_windows": r["windows"]
            }
        
        return {
            "progression_stages": [],
            "severity_levels": [],
            "cumulative_yield_impact": [],
            "days_between_stages": [],
            "intervention_windows": []
        }
    
    # ═══════════════════════════════════════════════════════════════════════
    # INTERVENTIONS
    # ═══════════════════════════════════════════════════════════════════════
    
    async def get_interventions_for_condition(
        self,
        condition_id: str,
        region_id: str,
        growth_stage_id: str,
        soil_type_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Get recommended interventions with contextual adjustments.
        
        Considers:
        - Treatment effectiveness for condition
        - Regional modifications
        - Growth stage timing (optimal/avoid)
        - Soil type dosage adjustments
        """
        query = """
        MATCH (condition:StressCondition {id: $condition_id})
        MATCH (intervention:Intervention)-[treats:TREATS]->(condition)
        MATCH (region:Region {id: $region_id})
        MATCH (stage:GrowthStage {id: $stage_id})
        
        // Regional modifications
        OPTIONAL MATCH (intervention)-[regional:MODIFIED_IN]->(region)
        
        // Growth stage timing
        OPTIONAL MATCH (intervention)-[optimal:OPTIMAL_DURING]->(stage)
        OPTIONAL MATCH (intervention)-[avoid:AVOID_DURING]->(stage)
        
        // Dosage information
        OPTIONAL MATCH (intervention)-[dosage:HAS_DOSAGE]->(product:Product)
        
        // Filter out interventions to avoid during this stage
        WHERE avoid IS NULL
        
        RETURN intervention.id as intervention_id,
               intervention.name as intervention_name,
               intervention.type as type,
               intervention.description as description,
               treats.effectiveness as effectiveness,
               treats.optimal_timing as optimal_timing,
               treats.effective_window as effective_window,
               treats.expected_response as expected_response,
               treats.cost_per_hectare as cost,
               regional.dosage_adjustment as regional_dose_adj,
               regional.timing_adjustment as timing_adj,
               regional.additional_constraints as regional_constraints,
               regional.local_regulations as regulations,
               optimal.effectiveness_multiplier as stage_bonus,
               dosage.base_amount as base_dose,
               dosage.unit as dose_unit,
               dosage.adjustments as dose_adjustments,
               product.name as product_name
        ORDER BY treats.effectiveness * COALESCE(optimal.effectiveness_multiplier, 1.0) DESC
        """
        
        results = await self.execute_query(query, {
            "condition_id": condition_id,
            "region_id": region_id,
            "stage_id": growth_stage_id
        })
        
        # Calculate adjusted dosages
        for r in results:
            base_dose = r.get("base_dose")
            if base_dose:
                adjusted = base_dose
                
                # Regional adjustment
                regional_adj = r.get("regional_dose_adj")
                if regional_adj:
                    adjusted *= regional_adj
                
                # Soil adjustment (from dose_adjustments)
                if soil_type_id and r.get("dose_adjustments"):
                    adjustments = r["dose_adjustments"]
                    if isinstance(adjustments, str):
                        adjustments = json.loads(adjustments)
                    for adj in adjustments:
                        if adj.get("factor") == "soil_type":
                            soil_adj = adj.get("values", {}).get(soil_type_id, 1.0)
                            adjusted *= soil_adj
                            break
                
                r["adjusted_dose"] = round(adjusted, 1)
            
            # Parse JSON fields
            if isinstance(r.get("expected_response"), str):
                r["expected_response"] = json.loads(r["expected_response"])
            if isinstance(r.get("effective_window"), str):
                r["effective_window"] = json.loads(r["effective_window"])
        
        return results
    
    async def check_intervention_conflicts(
        self,
        intervention_ids: List[str]
    ) -> List[Dict[str, Any]]:
        """
        Check for conflicts between planned interventions.
        
        Returns any conflicts with required gaps.
        """
        if len(intervention_ids) < 2:
            return []
        
        query = """
        UNWIND $intervention_ids as id1
        UNWIND $intervention_ids as id2
        WITH id1, id2 WHERE id1 < id2
        
        MATCH (i1:Intervention {id: id1})
        MATCH (i2:Intervention {id: id2})
        OPTIONAL MATCH (i1)-[conflict:CONFLICTS_WITH]->(i2)
        OPTIONAL MATCH (i2)-[conflict2:CONFLICTS_WITH]->(i1)
        
        WITH i1, i2, COALESCE(conflict, conflict2) as conflict
        WHERE conflict IS NOT NULL
        
        RETURN i1.name as intervention_1,
               i2.name as intervention_2,
               conflict.severity as severity,
               conflict.reason as reason,
               conflict.minimum_gap_hours as gap_hours,
               conflict.gap_direction as gap_direction,
               conflict.exception as exception
        """
        
        return await self.execute_query(query, {"intervention_ids": intervention_ids})
    
    async def get_intervention_synergies(
        self,
        intervention_id: str
    ) -> List[Dict[str, Any]]:
        """
        Get interventions that work well together.
        """
        query = """
        MATCH (intervention:Intervention {id: $intervention_id})
        MATCH (intervention)-[synergy:SYNERGIZES_WITH]->(other:Intervention)
        
        RETURN other.id as intervention_id,
               other.name as intervention_name,
               synergy.synergy_type as synergy_type,
               synergy.benefit as benefit,
               synergy.optimal_sequence as sequence,
               synergy.combined_effectiveness as combined_effectiveness
        ORDER BY synergy.combined_effectiveness DESC
        """
        
        return await self.execute_query(query, {"intervention_id": intervention_id})
    
    # ═══════════════════════════════════════════════════════════════════════
    # GROWTH STAGE & PHENOLOGY
    # ═══════════════════════════════════════════════════════════════════════
    
    async def get_growth_stage_sensitivity(
        self,
        growth_stage_id: str
    ) -> List[Dict[str, Any]]:
        """
        Get stress sensitivities for a growth stage.
        
        Critical for understanding yield impact multipliers.
        """
        query = """
        MATCH (stage:GrowthStage {id: $stage_id})
        MATCH (stage)-[sens:SENSITIVE_TO]->(condition:StressCondition)
        
        RETURN condition.id as condition_id,
               condition.name as condition_name,
               condition.category as category,
               sens.sensitivity_level as sensitivity,
               sens.critical_period as is_critical,
               sens.yield_impact_multiplier as yield_multiplier,
               sens.explanation as explanation
        ORDER BY sens.sensitivity_level DESC
        """
        
        return await self.execute_query(query, {"stage_id": growth_stage_id})
    
    async def get_vegetation_index_info(
        self,
        index_id: str
    ) -> Optional[Dict[str, Any]]:
        """
        Get detailed information about a vegetation index.
        """
        query = """
        MATCH (idx:VegetationIndex {id: $index_id})
        RETURN idx.id as id,
               idx.name as name,
               idx.full_name as full_name,
               idx.formula as formula,
               idx.value_range as value_range,
               idx.typical_vegetation_range as typical_range,
               idx.primary_sensitivity as primary_sensitivity,
               idx.secondary_sensitivity as secondary_sensitivity,
               idx.saturation_threshold as saturation_threshold,
               idx.soil_influence as soil_influence,
               idx.atmospheric_sensitivity as atmospheric_sensitivity
        """
        
        results = await self.execute_query(query, {"index_id": index_id})
        return results[0] if results else None


# Singleton instance
neo4j_client = Neo4jClient()
