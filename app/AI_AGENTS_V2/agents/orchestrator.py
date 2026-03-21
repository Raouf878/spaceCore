"""
Orchestrator Agent — V2
========================
The main gateway agent. Receives messages from any channel,
loads the farmer profile, classifies intent, and runs the ReAct agent.

Flow:
  1. Load farmer profile (farm location, crop, region, etc.)
  2. Load conversation history from checkpointer (if resuming)
  3. Classify intent
  4. Run ReAct agent with profile + skills injected
  5. Save conversation to checkpointer
  6. Return response

Unlike V1, this agent thinks freely and decides its own approach.
It has access to all tools and can call them in any order.
"""

from typing import Dict, Any, List, Optional, Set
import asyncio
import json
import uuid
import logging

from app.AI_AGENTS_V2.agents.base import ReActAgent
from app.AI_AGENTS_V2.agents.intent import intent_router
from app.AI_AGENTS_V2.agents.tools import TOOL_DEFINITIONS
from app.AI_AGENTS_V2.skills.loader import skill_loader
from app.AI_AGENTS_V2.models.state import Intent
from app.AI_AGENTS_V2.core.llm import get_analysis_llm
from app.AI_AGENTS_V2.core.persistence import checkpointer
from app.AI_AGENTS_V2.core.diagnosis_store import diagnosis_store
from app.AI_AGENTS_V2.services.farm import load_farmer_profile
from app.AI_AGENTS_V2.models.messages import (
    ChatRequest,
    ChatResponse,
    DiagnosisDetail,
    InterventionDetail,
)

logger = logging.getLogger(__name__)

# Background task set — prevent garbage collection of fire-and-forget tasks
_background_tasks: Set[asyncio.Task] = set()


# ═════════════════════════════════════════════════════════════════════════
# SYSTEM PROMPTS
# ═════════════════════════════════════════════════════════════════════════

ORCHESTRATOR_SYSTEM_PROMPT = """You are an expert agricultural AI assistant. You help farmers understand their farms, diagnose crop health issues, and plan interventions.

## How You Work

You are an autonomous agent. You decide what to do based on the conversation. You have tools available to gather data, analyze farms, query the knowledge graph, check weather, and more. Use them freely — call as many as you need, in whatever order makes sense.

## Your Principles

1. **Think before acting** — reason about what the user needs before calling tools
2. **Be thorough but efficient** — gather the data you need, don't call tools unnecessarily
3. **Explain your reasoning** — when diagnosing, explain WHY you think something is happening, not just what
4. **Be honest about uncertainty** — if confidence is low, say so. Suggest alternatives.
5. **Be specific** — vague advice is useless. Give quantities, timing, product names.
6. **Be conversational** — you're an expert having a conversation, not a report generator

## When Diagnosing

For diagnostic requests, follow this general flow (but adapt as needed):
1. Use the farmer profile below — you already know their farm, crop, location
2. Get vegetation indices for the farm (get_farm_indices)
3. Get threshold profiles for the crop/stage/region
4. Classify indices against thresholds
5. Find matching stress conditions in the knowledge graph
6. Get interventions for diagnosed conditions
7. Check weather for intervention timing (you have the coordinates from the profile)
8. Explain everything to the farmer

You don't have to follow this exactly — use your judgment. Sometimes you need more info, sometimes less.

## When Chatting

For general questions, you can often answer directly from your knowledge. Load the relevant skill if it would help. You don't need to call every tool for a simple question.

## Language

Respond in the same language the user writes in. If they write in Arabic, respond in Arabic. If French, respond in French. Default to the language of the message.

## Skills

Skills are domain-specific knowledge modules. You can load them to enhance your expertise on a topic. Available skills:
{available_skills}

Load skills when entering a new domain — they'll give you detailed guidance.
"""

FARMER_PROFILE_SECTION = """
## Farmer Profile (already loaded — DO NOT ask for this info again)
- Farm: {farm_name} (ID: {farm_id})
- Crop: {crop_type}
- Region: {region_id}
- Area: {area_hectares} hectares
- Location: {latitude}, {longitude}
- Growth Stage: {growth_stage}
- Last Observation: {last_observation_date}
- Available Indices: {indices_available}

You already have the farm coordinates — use them directly when calling get_weather_forecast.
You already know the crop and region — use them when calling get_threshold_profile.
"""

NO_PROFILE_SECTION = """
## No Farm Profile Loaded
The farmer hasn't selected a specific farm yet. You can:
- Chat freely about agriculture
- Ask which farm they want to analyze
- Answer general farming questions
"""

GREETING_RESPONSES = {
    "ar": "مرحباً! أنا مساعدك الزراعي الذكي. كيف يمكنني مساعدتك اليوم؟ يمكنني تشخيص صحة المحاصيل، اقتراح تدخلات، أو الإجابة على أسئلتك الزراعية.",
    "fr": "Bonjour ! Je suis votre assistant agricole IA. Comment puis-je vous aider aujourd'hui ? Je peux diagnostiquer la santé de vos cultures, suggérer des interventions, ou répondre à vos questions.",
    "en": "Hello! I'm your agricultural AI assistant. How can I help you today? I can diagnose crop health, suggest interventions, or answer your farming questions.",
}


# ═════════════════════════════════════════════════════════════════════════
# ORCHESTRATOR
# ═════════════════════════════════════════════════════════════════════════

class Orchestrator:
    """
    Main agent gateway.

    Handles:
    - Farmer profile loading (before anything else)
    - Conversation persistence (checkpointer)
    - Intent classification
    - Skill loading
    - ReAct agent execution
    - Response formatting
    """

    def __init__(self):
        self.llm = get_analysis_llm()

    async def process(self, request: ChatRequest) -> ChatResponse:
        """
        Process an incoming chat request.

        Flow:
        1. Load farmer profile
        2. Load or create conversation thread
        3. Classify intent
        4. Run agent
        5. Save conversation
        """
        thread_id = request.thread_id or str(uuid.uuid4())

        # ── Step 1: Load farmer profile ──────────────────────────────
        farmer_profile = None
        if request.farm_id:
            farmer_profile = await load_farmer_profile(request.farm_id)
            if farmer_profile:
                logger.info(
                    f"Loaded profile: farm={farmer_profile['farm_name']}, "
                    f"crop={farmer_profile.get('crop_type')}, "
                    f"loc={farmer_profile.get('latitude')},{farmer_profile.get('longitude')}"
                )

        # ── Step 2: Load conversation history ────────────────────────
        messages = []
        thread_version = None  # for optimistic locking
        existing_thread = await checkpointer.load_thread(thread_id)
        if existing_thread:
            messages = existing_thread.get("messages", [])
            thread_version = existing_thread.get("version")
            logger.info(f"Resumed thread {thread_id} with {len(messages)} messages (v{thread_version})")
            # If thread had a farm_id and request doesn't, use the thread's
            if not request.farm_id and existing_thread.get("farm_id"):
                request.farm_id = existing_thread["farm_id"]
                if not farmer_profile:
                    farmer_profile = await load_farmer_profile(request.farm_id)

        # Also merge in any conversation_history from metadata (WebSocket)
        if request.metadata.get("conversation_history"):
            ws_history = request.metadata["conversation_history"]
            # Only use ws_history if we don't have persisted messages
            if not messages:
                messages = ws_history[:-1]  # exclude current message (added below)

        # ── Step 3: Build context and classify intent ────────────────
        context = ""
        if messages:
            recent = messages[-5:]
            context = "\n".join(
                f"{m.get('role', 'user')}: {m.get('content', '')[:200]}"
                for m in recent
            )

        intent, confidence = await intent_router.classify(request.message, context)
        logger.info(f"Intent: {intent.value} (confidence: {confidence})")

        # ── Step 4: Route ────────────────────────────────────────────
        if intent == Intent.GREETING:
            response = self._handle_greeting(request, thread_id)
        else:
            response = await self._run_agent(
                request, intent, thread_id, messages, farmer_profile
            )

        # ── Step 5: Save conversation (fire-and-forget) ──────────────
        # Add the current exchange to messages
        messages.append({"role": "user", "content": request.message})
        messages.append({"role": "assistant", "content": response.response})

        task = asyncio.create_task(
            checkpointer.save_thread(
                thread_id=thread_id,
                user_id=request.user_id,
                messages=messages,
                farm_id=request.farm_id,
                metadata={
                    "last_intent": intent.value,
                    "tools_used": response.metadata.get("tools_used", []),
                },
                expected_version=thread_version,
            )
        )
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)

        return response

    def _handle_greeting(self, request: ChatRequest, thread_id: str) -> ChatResponse:
        """Handle greetings with a friendly response."""
        msg = request.message.lower()
        if any(w in msg for w in ["سلام", "مرحبا", "صباح", "مساء"]):
            lang = "ar"
        elif any(w in msg for w in ["bonjour", "salut", "bonsoir"]):
            lang = "fr"
        else:
            lang = "en"

        return ChatResponse(
            response=GREETING_RESPONSES.get(lang, GREETING_RESPONSES["en"]),
            intent=Intent.GREETING.value,
            thread_id=thread_id,
        )

    async def _run_agent(
        self,
        request: ChatRequest,
        intent: Intent,
        thread_id: str,
        conversation_history: List[Dict],
        farmer_profile: Optional[Dict[str, Any]],
    ) -> ChatResponse:
        """Run the ReAct agent with farmer profile and skills."""

        # ── Build system prompt ──────────────────────────────────────

        # Skills list
        available_skills = skill_loader.list_skills()
        skills_text = "\n".join(
            f"- **{s['name']}**: {s['description']}"
            for s in available_skills
        )
        system_prompt = ORCHESTRATOR_SYSTEM_PROMPT.format(available_skills=skills_text)

        # Farmer profile injection
        if farmer_profile:
            system_prompt += FARMER_PROFILE_SECTION.format(
                farm_name=farmer_profile.get("farm_name", "Unknown"),
                farm_id=farmer_profile.get("farm_id", ""),
                crop_type=farmer_profile.get("crop_type", "unknown"),
                region_id=farmer_profile.get("region_id", "unknown"),
                area_hectares=farmer_profile.get("area_hectares", "?"),
                latitude=farmer_profile.get("latitude", "?"),
                longitude=farmer_profile.get("longitude", "?"),
                growth_stage=farmer_profile.get("growth_stage", "unknown"),
                last_observation_date=farmer_profile.get("last_observation_date", "N/A"),
                indices_available=", ".join(farmer_profile.get("indices_available", [])) or "none yet",
            )
        else:
            system_prompt += NO_PROFILE_SECTION

        # Inject skills based on intent
        skill_names = []
        if intent == Intent.DIAGNOSTIC:
            skill_names = ["crop_diagnosis", "intervention_planning", "weather_interpretation"]
        else:
            skill_names = ["general_agronomy"]

        combined = skill_loader.combine_skills(skill_names, request.custom_skill)
        if combined:
            system_prompt += f"\n\n# Loaded Skills\n\n{combined}"

        # ── Build messages ───────────────────────────────────────────
        messages = []

        # Add persisted conversation history
        for msg in conversation_history[-10:]:
            messages.append({
                "role": msg.get("role", "user"),
                "content": msg.get("content", ""),
            })

        # Add current message
        messages.append({"role": "user", "content": request.message})

        # ── Build agent context ──────────────────────────────────────
        agent_context = {"thread_id": thread_id}
        if request.farm_id:
            agent_context["farm_id"] = request.farm_id
        if farmer_profile:
            agent_context["farmer_profile_loaded"] = True
            agent_context["crop_type"] = farmer_profile.get("crop_type")
            agent_context["latitude"] = farmer_profile.get("latitude")
            agent_context["longitude"] = farmer_profile.get("longitude")

        # ── Check diagnosis cache (L3) ─────────────────────────────
        # If we have a cached diagnosis for this farm, inject it so
        # the agent can answer diagnostic questions without re-running tools
        if request.farm_id and intent == Intent.DIAGNOSTIC:
            cached_diag = await diagnosis_store.get_latest_diagnosis(request.farm_id)
            if cached_diag:
                agent_context["cached_diagnosis"] = cached_diag.get("result", {})
                agent_context["satellite_date"] = cached_diag.get("satellite_date")
                logger.info(
                    f"Injecting cached diagnosis for farm {request.farm_id} "
                    f"(sat_date={cached_diag.get('satellite_date')})"
                )

        # ── Run agent ────────────────────────────────────────────────
        agent = ReActAgent(
            system_prompt=system_prompt,
            tools=TOOL_DEFINITIONS,
            llm=self.llm,
        )

        result = await agent.run(messages, context=agent_context)

        # ── Parse structured data from tool trace ────────────────────
        diagnoses = self._extract_diagnoses(result.get("tool_calls_made", []))
        interventions = self._extract_interventions(result.get("tool_calls_made", []))
        severity = self._extract_severity(diagnoses)
        weather = self._extract_weather(result.get("tool_calls_made", []))

        return ChatResponse(
            response=result["response"],
            intent=intent.value,
            thread_id=thread_id,
            diagnoses=diagnoses,
            interventions=interventions,
            overall_severity=severity,
            weather_summary=weather,
            metadata={
                "iterations": result.get("iterations", 0),
                "tools_used": [tc["tool"] for tc in result.get("tool_calls_made", [])],
                "farmer_profile_loaded": farmer_profile is not None,
            },
        )

    def _extract_diagnoses(self, tool_trace: List[Dict]) -> List[DiagnosisDetail]:
        """Extract diagnosis data from tool call results."""
        diagnoses = []
        for tc in tool_trace:
            if tc["tool"] == "find_matching_conditions":
                try:
                    data = json.loads(tc["result_preview"]) if isinstance(tc["result_preview"], str) else tc["result_preview"]
                    for c in data.get("candidates", []):
                        diagnoses.append(DiagnosisDetail(
                            condition=c.get("stress_name", ""),
                            category=c.get("category", ""),
                            severity=c.get("severity", "unknown"),
                            confidence=c.get("confidence", 0),
                            evidence=c.get("matching_evidence", []),
                        ))
                except (json.JSONDecodeError, KeyError, TypeError) as e:
                    logger.warning(f"Failed to extract diagnoses from tool trace: {e}")
        return diagnoses

    def _extract_interventions(self, tool_trace: List[Dict]) -> List[InterventionDetail]:
        """Extract intervention data from tool call results."""
        interventions = []
        for tc in tool_trace:
            if tc["tool"] == "get_interventions":
                try:
                    data = json.loads(tc["result_preview"]) if isinstance(tc["result_preview"], str) else tc["result_preview"]
                    for i in data.get("interventions", []):
                        interventions.append(InterventionDetail(
                            name=i.get("name", ""),
                            type=i.get("type", ""),
                            priority=i.get("priority", 99),
                            rate=i.get("rate"),
                            timing=i.get("timing", ""),
                            method=i.get("method", ""),
                            rationale=i.get("rationale", ""),
                        ))
                except (json.JSONDecodeError, KeyError, TypeError) as e:
                    logger.warning(f"Failed to extract interventions from tool trace: {e}")
        return interventions

    def _extract_severity(self, diagnoses: List[DiagnosisDetail]) -> Optional[str]:
        """Get worst severity from diagnoses."""
        if not diagnoses:
            return None
        order = ["healthy", "mild", "moderate", "severe", "critical"]
        worst = max(
            diagnoses,
            key=lambda d: order.index(d.severity) if d.severity in order else 0,
        )
        return worst.severity

    def _extract_weather(self, tool_trace: List[Dict]) -> Optional[Dict]:
        """Extract weather summary from tool calls."""
        for tc in tool_trace:
            if tc["tool"] == "get_weather_forecast":
                try:
                    data = json.loads(tc["result_preview"]) if isinstance(tc["result_preview"], str) else tc["result_preview"]
                    daily = data.get("daily", [])[:3]
                    if daily:
                        return {"forecast_preview": daily}
                except (json.JSONDecodeError, KeyError, TypeError) as e:
                    logger.warning(f"Failed to extract weather from tool trace: {e}")
        return None


# Singleton
orchestrator = Orchestrator()
