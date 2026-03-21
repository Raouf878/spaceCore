"""
Agent Tools
===========
All tools available to the V2 agent system.

Tools are defined as Anthropic-format tool schemas + async handler functions.
The agent calls tools via the ReAct loop — it decides which tools to use,
not a fixed pipeline.
"""

from typing import Dict, Any, List, Optional
import asyncio
import json
import logging

from app.AI_AGENTS_V2.graph_db.client import neo4j_client
from app.AI_AGENTS_V2.core.weather import weather_client
from app.AI_AGENTS_V2.core.diagnosis_store import diagnosis_store
from app.AI_AGENTS_V2.skills.loader import skill_loader
from app.AI_AGENTS_V2.services import farm as farm_service

logger = logging.getLogger(__name__)


def _require(args: Dict, *keys: str) -> Optional[str]:
    """Validate that required keys exist in args. Returns error message or None."""
    missing = [k for k in keys if k not in args or args[k] is None]
    if missing:
        return f"Missing required arguments: {', '.join(missing)}"
    return None


# ═════════════════════════════════════════════════════════════════════════
# TOOL DEFINITIONS (Anthropic format)
# ═════════════════════════════════════════════════════════════════════════

TOOL_DEFINITIONS = [
    {
        "name": "get_farm_data",
        "description": (
            "Get farm information including crop type, region, area, and location. "
            "Call this first when you need to understand the farm context."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "farm_id": {"type": "string", "description": "The farm ID"},
            },
            "required": ["farm_id"],
        },
    },
    {
        "name": "get_farm_indices",
        "description": (
            "Get current vegetation indices for a farm. "
            "Returns NDVI, NDRE, NDWI, EVI, SAVI, GNDVI, LAI, etc. "
            "with current values, previous values, and trends. "
            "This is the raw data you need for diagnosis."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "farm_id": {"type": "string", "description": "The farm ID"},
            },
            "required": ["farm_id"],
        },
    },
    {
        "name": "get_threshold_profile",
        "description": (
            "Get expected threshold ranges for vegetation indices given a specific "
            "crop, growth stage, and region. Use this to know what 'normal' looks like "
            "before classifying indices."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "crop_id": {"type": "string", "description": "Crop identifier (e.g., 'wheat', 'barley')"},
                "growth_stage_id": {"type": "string", "description": "Growth stage (e.g., 'bbch_21_30')"},
                "region_id": {"type": "string", "description": "Region identifier"},
            },
            "required": ["crop_id", "growth_stage_id", "region_id"],
        },
    },
    {
        "name": "classify_indices",
        "description": (
            "Classify vegetation indices against thresholds. "
            "Takes raw observations and thresholds, returns status (normal/stress/critical) "
            "and trend (stable/declining/rising) for each index. "
            "You must call get_threshold_profile first to get the thresholds."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "observations": {
                    "type": "object",
                    "description": "Dict of index_id -> {value, previous_value, days_since_previous}",
                },
                "thresholds": {
                    "type": "object",
                    "description": "Threshold profile from get_threshold_profile",
                },
            },
            "required": ["observations", "thresholds"],
        },
    },
    {
        "name": "find_matching_conditions",
        "description": (
            "Query the knowledge graph for stress conditions that match the observed "
            "index patterns. Returns candidate diagnoses with confidence scores. "
            "Call this after classifying indices."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "classified_indices": {
                    "type": "object",
                    "description": "Classified index data from classify_indices",
                },
                "crop_id": {"type": "string", "description": "Crop identifier"},
            },
            "required": ["classified_indices"],
        },
    },
    {
        "name": "get_interventions",
        "description": (
            "Get recommended interventions for a diagnosed stress condition from the "
            "knowledge graph. Returns specific treatments with rates, timing, and methods."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "stress_condition_id": {"type": "string", "description": "The stress condition ID from diagnosis"},
                "region_id": {"type": "string", "description": "Region for region-specific recommendations"},
            },
            "required": ["stress_condition_id", "region_id"],
        },
    },
    {
        "name": "get_stress_progression",
        "description": (
            "Get the progression path for a stress condition — what happens if left untreated? "
            "Returns stages, severity escalation, yield impact, and time windows."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "stress_condition_id": {"type": "string", "description": "The condition to check"},
            },
            "required": ["stress_condition_id"],
        },
    },
    {
        "name": "get_differential_diagnosis",
        "description": (
            "Get conditions commonly confused with the current diagnosis, "
            "along with key differentiators. Use this when confidence is moderate."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "condition_id": {"type": "string", "description": "The condition ID to check"},
            },
            "required": ["condition_id"],
        },
    },
    {
        "name": "get_weather_forecast",
        "description": (
            "Get weather forecast from OpenMeteo for a location. "
            "Returns temperature, precipitation, wind, humidity, ET0, soil moisture. "
            "Use this for intervention timing and disease risk assessment."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "latitude": {"type": "number", "description": "Latitude"},
                "longitude": {"type": "number", "description": "Longitude"},
                "days": {"type": "integer", "description": "Forecast days (1-16)", "default": 7},
            },
            "required": ["latitude", "longitude"],
        },
    },
    {
        "name": "analyze_weather_conditions",
        "description": (
            "Analyze weather forecast for agricultural suitability. "
            "Returns per-day flags: spraying suitable, irrigation needed, disease risk, etc. "
            "Call get_weather_forecast first."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "forecast": {"type": "object", "description": "Forecast data from get_weather_forecast"},
            },
            "required": ["forecast"],
        },
    },
    {
        "name": "load_skill",
        "description": (
            "Load domain-specific knowledge to help you handle a particular topic. "
            "Available skills: crop_diagnosis, intervention_planning, weather_interpretation, general_agronomy. "
            "Load relevant skills before tackling specialized tasks."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "skill_name": {
                    "type": "string",
                    "description": "Name of the skill to load",
                    "enum": ["crop_diagnosis", "intervention_planning", "weather_interpretation", "general_agronomy"],
                },
            },
            "required": ["skill_name"],
        },
    },
    {
        "name": "search_knowledge_graph",
        "description": (
            "Free-text search across the agricultural knowledge graph. "
            "Use this when you need to look up specific agricultural knowledge "
            "that might be stored in the graph."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "check_intervention_conflicts",
        "description": (
            "Check if multiple planned interventions conflict with each other. "
            "Returns conflicts with severity and required time gaps."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "intervention_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of intervention IDs to check",
                },
            },
            "required": ["intervention_ids"],
        },
    },
]


# ═════════════════════════════════════════════════════════════════════════
# TOOL HANDLERS
# ═════════════════════════════════════════════════════════════════════════

async def handle_tool_call(name: str, arguments: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> str:
    """
    Execute a tool call and return the result as a string.
    The agent receives this as an observation in its ReAct loop.
    Context is the agent_context dict (farm_id, thread_id, etc.).
    """
    try:
        handler = TOOL_HANDLERS.get(name)
        if not handler:
            return json.dumps({"error": f"Unknown tool: {name}. Available tools: {list(TOOL_HANDLERS.keys())}"})
        # Inject context into args so handlers can access farm_id, etc.
        if context:
            arguments["_context"] = context
        result = await handler(arguments)
        return json.dumps(result, default=str, ensure_ascii=False)
    except Exception as e:
        logger.error(f"Tool '{name}' failed: {e}", exc_info=True)
        return json.dumps({"error": f"Tool '{name}' failed: {str(e)}"})


async def _get_farm_data(args: Dict) -> Dict:
    err = _require(args, "farm_id")
    if err:
        return {"error": err}
    farm = await farm_service.get_farm(args["farm_id"])
    if not farm:
        return {"error": f"Farm '{args['farm_id']}' not found"}
    return farm


async def _get_farm_indices(args: Dict) -> Dict:
    err = _require(args, "farm_id")
    if err:
        return {"error": err}

    farm_id = args["farm_id"]
    ctx = args.get("_context", {})

    data = await farm_service.get_farm_indices(farm_id)
    if not data:
        return {"error": f"No index data found for farm '{farm_id}'"}

    # Store the satellite date in context so downstream tools can use it for caching
    satellite_date = data.get("date") or data.get("observation_date")
    if satellite_date and ctx:
        ctx["satellite_date"] = str(satellite_date)

    return data


async def _get_threshold_profile(args: Dict) -> Dict:
    err = _require(args, "crop_id", "growth_stage_id", "region_id")
    if err:
        return {"error": err}
    profile = await neo4j_client.get_threshold_profile(
        crop_id=args["crop_id"],
        growth_stage_id=args["growth_stage_id"],
        region_id=args["region_id"],
    )
    if not profile:
        return {"error": "No threshold profile found for this context", "context": args}
    return profile


async def _classify_indices(args: Dict) -> Dict:
    """Classify indices against thresholds — pure logic, no DB call."""
    err = _require(args, "observations")
    if err:
        return {"error": err}

    observations = args["observations"]
    thresholds = args.get("thresholds", {})
    classified = {}

    for idx_id, obs in observations.items():
        value = obs.get("value")
        if value is None:
            continue

        previous = obs.get("previous_value")
        days = obs.get("days_since_previous", 5)
        if hasattr(days, "days"):
            days = days.days
        if not isinstance(days, (int, float)) or days <= 0:
            days = 5

        classification = {
            "value": value,
            "status": "normal",
            "trend": "stable",
            "deviation": 0.0,
        }

        # Classify against thresholds
        if idx_id in thresholds:
            thresh = thresholds[idx_id]
            optimal_min = thresh.get("optimal_min", 0)
            optimal_max = thresh.get("optimal_max", 1)
            stress_min = thresh.get("stress_min", optimal_min * 0.8)
            stress_max = thresh.get("stress_max", optimal_max * 1.2)
            critical_below = thresh.get("critical_below", stress_min * 0.7)
            critical_above = thresh.get("critical_above")

            if value < critical_below:
                classification["status"] = "critical_low"
                classification["deviation"] = (critical_below - value) / max(abs(critical_below), 0.01)
            elif value < stress_min:
                classification["status"] = "stress_low"
                classification["deviation"] = (stress_min - value) / max(abs(stress_min), 0.01)
            elif value < optimal_min:
                classification["status"] = "low"
                classification["deviation"] = (optimal_min - value) / max(abs(optimal_min), 0.01)
            elif critical_above and value > critical_above:
                classification["status"] = "critical_high"
                classification["deviation"] = (value - critical_above) / max(abs(critical_above), 0.01)
            elif value > stress_max:
                classification["status"] = "stress_high"
                classification["deviation"] = (value - stress_max) / max(abs(stress_max), 0.01)
            elif value > optimal_max:
                classification["status"] = "high"
                classification["deviation"] = (value - optimal_max) / max(abs(optimal_max), 0.01)

        # Classify trend (days is guaranteed > 0 from above)
        if previous is not None:
            daily_change = (value - previous) / days
            if daily_change < -0.02:
                classification["trend"] = "declining_rapid"
            elif daily_change < -0.008:
                classification["trend"] = "declining"
            elif daily_change > 0.02:
                classification["trend"] = "rising_rapid"
            elif daily_change > 0.008:
                classification["trend"] = "rising"

        classified[idx_id] = classification

    return {"classified_indices": classified}


async def _find_matching_conditions(args: Dict) -> Dict:
    """Match classified indices against stress condition signatures in the knowledge graph."""
    err = _require(args, "classified_indices")
    if err:
        return {"error": err}

    classified = args["classified_indices"]

    # Find abnormal indices
    abnormal = [
        idx_id for idx_id, cls in classified.items()
        if cls.get("status", "normal") != "normal"
        or cls.get("trend", "stable") in ("declining", "declining_rapid")
    ]

    if not abnormal:
        return {"candidates": [], "message": "All indices are within normal range"}

    # Get all stress conditions with signatures
    all_conditions = await neo4j_client.get_all_stress_conditions()

    # Score each condition against observations
    scored = []
    for condition in all_conditions:
        index_conditions = condition.get("index_conditions", [])
        if isinstance(index_conditions, str):
            try:
                index_conditions = json.loads(index_conditions)
            except (json.JSONDecodeError, TypeError):
                continue

        min_match = condition.get("min_match", 2)
        total_weight = 0
        matched_weight = 0
        matched_evidence = []
        required_missing = False

        for ic in index_conditions:
            idx_id = ic.get("index_id")
            expected = ic.get("direction")
            weight = ic.get("weight", 1.0)
            required = ic.get("required", False)
            total_weight += weight

            if idx_id not in classified:
                if required:
                    required_missing = True
                    break
                continue

            cls = classified[idx_id]
            match = False

            if expected == "low":
                match = cls["status"] in ("low", "stress_low", "critical_low")
            elif expected == "high":
                match = cls["status"] in ("high", "stress_high", "critical_high")
            elif expected == "declining":
                match = cls["trend"] in ("declining", "declining_rapid")
            elif expected == "rising":
                match = cls["trend"] in ("rising", "rising_rapid")
            elif expected == "stable":
                match = cls["trend"] == "stable" and cls["status"] == "normal"

            if match:
                matched_weight += weight
                matched_evidence.append(
                    f"{idx_id}: {cls['value']:.3f} ({cls['status']}, {cls['trend']})"
                )
            elif required:
                required_missing = True
                break

        if required_missing:
            continue

        confidence = matched_weight / total_weight if total_weight > 0 else 0.0
        if len(matched_evidence) < min_match:
            confidence *= 0.5

        conf_threshold = condition.get("confidence_threshold", 0.5)
        if confidence >= conf_threshold * 0.8:
            # Determine severity
            max_dev = max(
                [classified[ic["index_id"]].get("deviation", 0)
                 for ic in index_conditions if ic.get("index_id") in classified],
                default=0,
            )
            if max_dev > 0.5:
                severity = "critical"
            elif max_dev > 0.3:
                severity = "severe"
            elif max_dev > 0.15:
                severity = "moderate"
            else:
                severity = "mild"

            scored.append({
                "stress_condition_id": condition["id"],
                "stress_name": condition["name"],
                "category": condition["category"],
                "description": condition.get("description", ""),
                "severity": severity,
                "confidence": round(confidence, 3),
                "matching_evidence": matched_evidence,
            })

    scored.sort(key=lambda x: x["confidence"], reverse=True)

    # Deduplicate: top per category, max 3
    final = []
    seen = set()
    for c in scored:
        cat = c["category"]
        if cat in seen and c["confidence"] < 0.75:
            continue
        final.append(c)
        seen.add(cat)
        if len(final) >= 3:
            break

    result = {"candidates": final, "abnormal_indices": abnormal}

    # Cache the diagnosis result using context (farm_id comes from orchestrator, not LLM args)
    ctx = args.get("_context", {})
    farm_id = ctx.get("farm_id")
    satellite_date = ctx.get("satellite_date")
    if farm_id and satellite_date and final:
        asyncio.create_task(
            diagnosis_store.save_diagnosis(
                farm_id=farm_id,
                satellite_date=satellite_date,
                diagnosis={
                    "stress_conditions": final,
                    "abnormal_indices": abnormal,
                    "classified_indices": classified,
                },
            )
        )

    return result


async def _get_interventions(args: Dict) -> Dict:
    err = _require(args, "stress_condition_id", "region_id")
    if err:
        return {"error": err}
    results = await neo4j_client.get_interventions(
        stress_condition_id=args["stress_condition_id"],
        region_id=args["region_id"],
    )
    return {"interventions": results}


async def _get_stress_progression(args: Dict) -> Dict:
    err = _require(args, "stress_condition_id")
    if err:
        return {"error": err}
    return await neo4j_client.get_stress_progression(args["stress_condition_id"])


async def _get_differential_diagnosis(args: Dict) -> Dict:
    err = _require(args, "condition_id")
    if err:
        return {"error": err}
    results = await neo4j_client.get_differential_diagnosis(args["condition_id"])
    return {"differentials": results}


async def _get_weather_forecast(args: Dict) -> Dict:
    err = _require(args, "latitude", "longitude")
    if err:
        return {"error": err}
    forecast = await weather_client.get_forecast(
        latitude=args["latitude"],
        longitude=args["longitude"],
        days=args.get("days", 7),
    )
    # Warn if mock data was returned
    if forecast.get("_mock"):
        forecast["warning"] = (
            "Weather API was unreachable. This is estimated data, not a real forecast. "
            "Do not make critical decisions based on this data."
        )
    return forecast


async def _analyze_weather_conditions(args: Dict) -> Dict:
    err = _require(args, "forecast")
    if err:
        return {"error": err}
    forecast = args["forecast"]
    if forecast.get("_mock"):
        return {
            "warning": "Analysis based on estimated data (weather API was unreachable)",
            "analysis": weather_client.analyze_conditions(forecast),
        }
    analysis = weather_client.analyze_conditions(forecast)
    return {"analysis": analysis}


async def _load_skill(args: Dict) -> Dict:
    err = _require(args, "skill_name")
    if err:
        return {"error": err}
    content = skill_loader.load_skill(args["skill_name"])
    if content:
        return {"skill": args["skill_name"], "content": content}
    available = [s["name"] for s in skill_loader.list_skills()]
    return {"error": f"Skill '{args['skill_name']}' not found", "available": available}


async def _search_knowledge_graph(args: Dict) -> Dict:
    err = _require(args, "query")
    if err:
        return {"error": err}
    results = await neo4j_client.search_knowledge(args["query"])
    return {"results": results}


async def _check_intervention_conflicts(args: Dict) -> Dict:
    err = _require(args, "intervention_ids")
    if err:
        return {"error": err}
    conflicts = await neo4j_client.check_intervention_conflicts(args["intervention_ids"])
    return {"conflicts": conflicts}


# ── Handler registry ─────────────────────────────────────────────────────

TOOL_HANDLERS = {
    "get_farm_data": _get_farm_data,
    "get_farm_indices": _get_farm_indices,
    "get_threshold_profile": _get_threshold_profile,
    "classify_indices": _classify_indices,
    "find_matching_conditions": _find_matching_conditions,
    "get_interventions": _get_interventions,
    "get_stress_progression": _get_stress_progression,
    "get_differential_diagnosis": _get_differential_diagnosis,
    "get_weather_forecast": _get_weather_forecast,
    "analyze_weather_conditions": _analyze_weather_conditions,
    "load_skill": _load_skill,
    "search_knowledge_graph": _search_knowledge_graph,
    "check_intervention_conflicts": _check_intervention_conflicts,
}
