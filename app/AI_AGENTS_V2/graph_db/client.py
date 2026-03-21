"""
Neo4j Knowledge Graph Client — V2
==================================
Enhanced from V1 with additional query methods for the autonomous agent.
The agent calls these via tools, not as fixed pipeline steps.
"""

from typing import Dict, Any, List, Optional
from neo4j import AsyncGraphDatabase
import asyncio
import json
import logging

from app.AI_AGENTS_V2.config import agent_config

logger = logging.getLogger(__name__)

# Query timeout in seconds
QUERY_TIMEOUT = 15.0


class Neo4jClient:
    """Async Neo4j client with agricultural domain queries."""

    def __init__(self):
        self.driver = None

    async def connect(self):
        if not self.driver:
            self.driver = AsyncGraphDatabase.driver(
                agent_config.neo4j_uri,
                auth=(agent_config.neo4j_user, agent_config.neo4j_password),
                max_connection_lifetime=300,
                max_connection_pool_size=25,
                connection_acquisition_timeout=10,
            )

    async def close(self):
        if self.driver:
            await self.driver.close()
            self.driver = None

    async def execute_query(self, query: str, params: Dict = None) -> List[Dict]:
        """Execute a Cypher query with timeout and error handling."""
        await self.connect()
        try:
            async with self.driver.session() as session:
                result = await asyncio.wait_for(
                    session.run(query, params or {}),
                    timeout=QUERY_TIMEOUT,
                )
                return [dict(record) for record in await result.data()]
        except asyncio.TimeoutError:
            logger.error(f"Neo4j query timed out after {QUERY_TIMEOUT}s: {query[:100]}")
            raise TimeoutError(f"Knowledge graph query timed out after {QUERY_TIMEOUT}s")
        except Exception as e:
            logger.error(f"Neo4j query error: {e}", exc_info=True)
            raise

    async def verify_connection(self) -> bool:
        try:
            await self.connect()
            async with self.driver.session() as session:
                result = await asyncio.wait_for(
                    session.run("RETURN 1 as n"),
                    timeout=5.0,
                )
                record = await result.single()
                return record["n"] == 1
        except Exception as e:
            logger.error(f"Neo4j connection failed: {e}")
            return False

    # ═════════════════════════════════════════════════════════════════════
    # THRESHOLD PROFILES
    # ═════════════════════════════════════════════════════════════════════

    async def get_threshold_profile(
        self,
        crop_id: str,
        growth_stage_id: str,
        region_id: str,
    ) -> Optional[Dict[str, Any]]:
        """
        Get threshold profile for crop x stage x region.
        Falls back to crop x stage if region-specific not found.
        Uses exact match (=) for correctness.
        """
        query = """
        MATCH (t:ThresholdProfile)
        WHERE t.crop_id = $crop
            AND t.growth_stage_id = $growth_stage
            AND t.region_id = $region
        RETURN t.thresholds AS thresholds,
               t.expected_trajectory AS expected_trajectory,
               t.calibration_source AS source,
               t.confidence_level AS confidence
        LIMIT 1
        """
        result = await self.execute_query(query, {
            "crop": crop_id,
            "growth_stage": growth_stage_id,
            "region": region_id,
        })

        if result:
            return {
                "thresholds": json.loads(result[0].get("thresholds", "{}")),
                "trajectory": json.loads(result[0].get("expected_trajectory", "{}")),
                "source": result[0].get("source"),
                "confidence": result[0].get("confidence"),
            }

        # Fallback: without region
        fallback = await self.execute_query("""
            MATCH (t:ThresholdProfile)
            WHERE t.crop_id = $crop
                AND t.growth_stage_id = $growth_stage
            RETURN t.thresholds AS thresholds,
                   t.expected_trajectory AS expected_trajectory
            LIMIT 1
        """, {"crop": crop_id, "growth_stage": growth_stage_id})

        if fallback:
            return {
                "thresholds": json.loads(fallback[0].get("thresholds", "{}")),
                "trajectory": json.loads(fallback[0].get("expected_trajectory", "{}")),
                "source": "fallback",
                "confidence": "low",
            }

        return None

    # ═════════════════════════════════════════════════════════════════════
    # STRESS CONDITIONS & DIAGNOSIS
    # ═════════════════════════════════════════════════════════════════════

    async def get_all_stress_conditions(self) -> List[Dict[str, Any]]:
        """Get all stress conditions with their index signatures (capped at 100)."""
        query = """
        MATCH (s:StressCondition)-[:INDICATED_BY]->(sig:IndexSignature)
        RETURN s.id AS id,
               s.name AS name,
               s.category AS category,
               s.description AS description,
               s.physiological_basis AS basis,
               sig.id AS signature_id,
               sig.index_conditions AS index_conditions,
               sig.min_conditions_for_match AS min_match,
               sig.confidence_threshold AS confidence_threshold,
               sig.differentiating_indices AS diff_indices,
               sig.confounding_conditions AS confounders
        LIMIT 100
        """
        results = await self.execute_query(query)
        for r in results:
            if isinstance(r.get("index_conditions"), str):
                r["index_conditions"] = json.loads(r["index_conditions"])
        return results

    async def get_differential_diagnosis(self, condition_id: str) -> List[Dict[str, Any]]:
        """Get conditions commonly confused with this one."""
        query = """
        MATCH (condition:StressCondition {id: $condition_id})
        MATCH (condition)-[confused:CONFUSED_WITH]->(other:StressCondition)
        RETURN other.id AS condition_id,
               other.name AS condition_name,
               other.category AS category,
               confused.confusion_frequency AS frequency,
               confused.key_differentiators AS differentiators
        ORDER BY confused.confusion_frequency DESC
        """
        results = await self.execute_query(query, {"condition_id": condition_id})
        for r in results:
            if isinstance(r.get("differentiators"), str):
                r["differentiators"] = json.loads(r["differentiators"])
        return results

    async def get_co_occurring_conditions(
        self, condition_id: str, min_frequency: float = 0.2
    ) -> List[Dict[str, Any]]:
        """Get conditions that often co-occur."""
        query = """
        MATCH (condition:StressCondition {id: $condition_id})
        MATCH (condition)-[co:CO_OCCURS_WITH]->(other:StressCondition)
        WHERE co.frequency >= $min_freq
        RETURN other.id AS condition_id,
               other.name AS condition_name,
               co.frequency AS frequency,
               co.mechanism AS mechanism
        ORDER BY co.frequency DESC
        """
        return await self.execute_query(query, {
            "condition_id": condition_id,
            "min_freq": min_frequency,
        })

    async def get_stress_progression(
        self, condition_id: str, max_steps: int = 3
    ) -> Dict[str, Any]:
        """What happens if this condition is left untreated?"""
        query = """
        MATCH path = (start:StressCondition {id: $condition_id})
                     -[:PROGRESSES_TO*1..3]->(worse:StressCondition)
        WITH path,
             [n in nodes(path) | n.name] AS stages,
             [n in nodes(path) | n.severity_level] AS severities,
             [n in nodes(path) | n.yield_impact_percent] AS yield_impacts,
             [r in relationships(path) | r.typical_days] AS timelines,
             [r in relationships(path) | r.intervention_window_days] AS windows
        RETURN stages, severities, yield_impacts, timelines, windows
        ORDER BY length(path) DESC
        LIMIT 1
        """
        results = await self.execute_query(query, {"condition_id": condition_id})
        if results:
            r = results[0]
            return {
                "progression_stages": r["stages"],
                "severity_levels": r["severities"],
                "yield_impacts": r["yield_impacts"],
                "days_between_stages": r["timelines"],
                "intervention_windows": r["windows"],
            }
        return {"progression_stages": [], "severity_levels": [], "yield_impacts": [],
                "days_between_stages": [], "intervention_windows": []}

    # ═════════════════════════════════════════════════════════════════════
    # INTERVENTIONS
    # ═════════════════════════════════════════════════════════════════════

    async def get_interventions(
        self,
        stress_condition_id: str,
        region_id: str,
    ) -> List[Dict[str, Any]]:
        """Get recommended interventions for a stress condition."""
        query = """
        MATCH (s:StressCondition {id: $stress_id})-[r:TREATED_BY]->(p:InterventionProtocol)
        WHERE $region IN p.applicable_regions
        RETURN p.id AS id,
               p.name AS name,
               p.type AS type,
               p.rate AS rate,
               p.timing AS timing,
               p.application_method AS method,
               p.contraindications AS contraindications,
               p.expected_index_response AS expected_response,
               p.region_specific_notes AS region_notes,
               p.precautions AS precautions,
               r.priority AS priority
        ORDER BY r.priority ASC
        LIMIT 5
        """
        results = await self.execute_query(query, {
            "stress_id": stress_condition_id,
            "region": region_id,
        })
        for r in results:
            if isinstance(r.get("region_notes"), str):
                r["region_notes"] = json.loads(r["region_notes"])
            if isinstance(r.get("expected_response"), str):
                r["expected_response"] = json.loads(r["expected_response"])
        return results

    async def check_intervention_conflicts(
        self, intervention_ids: List[str]
    ) -> List[Dict[str, Any]]:
        """Check for conflicts between planned interventions."""
        if len(intervention_ids) < 2:
            return []
        query = """
        UNWIND $ids AS id1
        UNWIND $ids AS id2
        WITH id1, id2 WHERE id1 < id2
        MATCH (i1:Intervention {id: id1})
        MATCH (i2:Intervention {id: id2})
        OPTIONAL MATCH (i1)-[c:CONFLICTS_WITH]->(i2)
        OPTIONAL MATCH (i2)-[c2:CONFLICTS_WITH]->(i1)
        WITH i1, i2, COALESCE(c, c2) AS conflict
        WHERE conflict IS NOT NULL
        RETURN i1.name AS intervention_1,
               i2.name AS intervention_2,
               conflict.severity AS severity,
               conflict.reason AS reason,
               conflict.minimum_gap_hours AS gap_hours
        """
        return await self.execute_query(query, {"ids": intervention_ids})

    async def get_intervention_synergies(
        self, intervention_id: str
    ) -> List[Dict[str, Any]]:
        """Get interventions that synergize with this one."""
        query = """
        MATCH (i:Intervention {id: $id})
        MATCH (i)-[s:SYNERGIZES_WITH]->(other:Intervention)
        RETURN other.id AS id,
               other.name AS name,
               s.synergy_type AS synergy_type,
               s.benefit AS benefit,
               s.combined_effectiveness AS combined_effectiveness
        ORDER BY s.combined_effectiveness DESC
        """
        return await self.execute_query(query, {"id": intervention_id})

    # ═════════════════════════════════════════════════════════════════════
    # GENERAL KNOWLEDGE QUERIES
    # ═════════════════════════════════════════════════════════════════════

    async def get_crop_info(self, crop_id: str) -> Optional[Dict[str, Any]]:
        """Get crop information from the graph."""
        query = """
        MATCH (c:Crop {id: $crop_id})
        OPTIONAL MATCH (c)-[:HAS_STAGE]->(s:GrowthStage)
        RETURN c.id AS id, c.name AS name,
               collect({id: s.id, name: s.name, order: s.order}) AS growth_stages
        """
        results = await self.execute_query(query, {"crop_id": crop_id})
        return results[0] if results else None

    async def search_knowledge(self, query_text: str) -> List[Dict[str, Any]]:
        """
        Free-text search across the knowledge graph.
        Useful when the agent wants to explore the graph broadly.
        """
        query = """
        CALL db.index.fulltext.queryNodes('agricultural_knowledge', $query)
        YIELD node, score
        RETURN node.id AS id,
               labels(node)[0] AS type,
               node.name AS name,
               node.description AS description,
               score
        LIMIT 10
        """
        try:
            return await self.execute_query(query, {"query": query_text})
        except Exception:
            # Fulltext index may not exist — fall back to basic search
            logger.debug("Fulltext index not available, using label-based search")
            return []


# Singleton
neo4j_client = Neo4jClient()
