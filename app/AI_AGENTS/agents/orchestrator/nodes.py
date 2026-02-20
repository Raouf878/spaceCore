"""
Orchestrator Agent Nodes
========================
Node functions for the main orchestrator workflow.
"""

from typing import Dict, Any, List
from datetime import date
import json

from langchain_core.messages import HumanMessage, AIMessage

from app.AI_AGENTS.agents.orchestrator.state import (
    OrchestratorState,
    Intent,
    ProposedTask,
    TaskStatus
)
from app.AI_AGENTS.agents.orchestrator.router import intent_router
from app.AI_AGENTS.core.llm import get_analysis_llm
from app.AI_AGENTS.core.weather import weather_client
from app.AI_AGENTS.services.farm_services import farm_service
from app.AI_AGENTS.services.farm_services import task_service

llm = get_analysis_llm()


async def classify_intent(state: OrchestratorState) -> Dict[str, Any]:
    """
    Classify user intent to route to appropriate agent.
    
    This is the entry point - determines which specialist agent to invoke.
    """
    messages = state['messages']
    last_message = messages[-1].content if messages else ""
    
    # Check if we're in task confirmation flow
    if state.get('tasks_pending_confirmation') and state.get('proposed_tasks'):
        confirmation_keywords = [
            'confirm', 'yes', 'ok', 'good', 'approve', 'looks good', 'accept',
            'change', 'modify', 'move', 'reschedule', 'update',
            'skip', 'reject', 'no', 'cancel', 'remove', 'delete'
        ]
        if any(kw in last_message.lower() for kw in confirmation_keywords):
            return {
                "current_intent": Intent.TASK_CONFIRMATION,
                "intent_confidence": 0.95
            }
    
    # Build context from recent messages
    context = ""
    if len(messages) > 1:
        context = "\n".join([
            f"{type(m).__name__}: {m.content[:100]}"
            for m in messages[-5:-1]
        ])

    # Always use LLM for classification (using configured routing model)
    intent, confidence = await intent_router.classify_intent(last_message, context)

    return {
        "current_intent": intent,
        "intent_confidence": confidence
    }


async def load_context(state: OrchestratorState) -> Dict[str, Any]:
    """
    Load farm/field context and weather data.
    
    Prepares shared context used by multiple downstream agents.
    """
    user_id = state['user_id']
    farm_id = state.get('farm_id')
    intent = state.get('current_intent')
    
    # Always initialize weather_forecast to ensure we return at least one field
    updates = {"weather_forecast": None}
    
    # Load weather for task planning and diagnostics
    if intent in [Intent.TASK_PLANNING, Intent.DIAGNOSTIC, Intent.FIELD_STATUS]:
        planning_days = state.get('planning_horizon_days') or 7
        
        if farm_id:
            try:
                farm = await farm_service.get_farm(farm_id)
                if farm and hasattr(farm, 'location') and farm.location:
                    forecast = await weather_client.get_forecast(
                        lat=farm.location.latitude,
                        lon=farm.location.longitude,
                        days=planning_days
                    )
                    updates['weather_forecast'] = forecast
            except Exception as e:
                print(f"Weather fetch error: {e}")
                updates['weather_forecast'] = None
    
    return updates


async def run_diagnostic_agent(state: OrchestratorState) -> Dict[str, Any]:
    """
    Run diagnostic agent for farms (treating each farm as a field).
    
    Invokes the diagnostic subgraph for each farm and aggregates results.
    """
    # Import here to avoid circular imports
    from app.AI_AGENTS.agents.diagnostic.graph import diagnostic_agent
    
    field_ids = state.get('selected_field_ids', [])
    farm_id = state.get('farm_id')
    
    # Get farm data - in this system farms are treated as fields
    if not field_ids and farm_id:
        fields = await farm_service.get_farm_fields(farm_id)
        field_ids = [f.id for f in fields] if fields else []
    
    all_diagnoses = []
    
    for field_id in field_ids:
        try:
            field_data = await farm_service.get_field_with_indices(field_id)
            
            if not field_data:
                print(f"No data found for field/farm {field_id}")
                continue
            
            # Get field/farm name safely
            field_name = field_data.name if field_data else field_id
            
            # Build index observations from current indices
            index_observations = {}
            indices = ['ndvi', 'evi', 'savi', 'msavi', 'gndvi', 'ndre',
                      'ndwi', 'cig', 'cire', 'arvi', 'ndmi', 'lai']

            # Ensure days_since_previous is an integer
            days_since = field_data.days_since_previous
            if hasattr(days_since, 'days'):
                days_since = days_since.days
            elif days_since is None:
                days_since = 5

            if field_data.current_indices:
                for idx in indices:
                    value = getattr(field_data.current_indices, idx, None)
                    if value is not None:
                        previous = None
                        if field_data.previous_indices:
                            previous = getattr(field_data.previous_indices, idx, None)

                        index_observations[idx] = {
                            "index_id": idx,
                            "value": value,
                            "previous_value": previous,
                            "days_since_previous": days_since
                        }
            
            # Run diagnostic agent
            diagnostic_state = {
                "field_id": field_id,
                "field_name": field_name,
                "crop_id": field_data.crop_id,
                "growth_stage_id": field_data.current_growth_stage,
                "region_id": field_data.region_id,
                "index_observations": index_observations,
                "threshold_profile": None,
                "classified_indices": {},
                "candidate_conditions": [],
                "scored_candidates": [],
                "diagnoses": [],
                "primary_diagnosis": None,
                "overall_severity": "healthy",
                "interventions": [],
                "summary_text": "",
                "detailed_analysis": "",
                "error": None
            }
            
            result = await diagnostic_agent.ainvoke(diagnostic_state)
            
            # Add field/farm info to diagnoses
            for diagnosis in result.get('diagnoses', []):
                diagnosis['field_id'] = field_id
                diagnosis['field_name'] = field_name
                all_diagnoses.append(diagnosis)
            
            # If no issues, add healthy status
            if not result.get('diagnoses'):
                all_diagnoses.append({
                    "field_id": field_id,
                    "field_name": field_name,
                    "stress_condition_id": None,
                    "stress_name": None,
                    "severity": "healthy",
                    "confidence": 1.0,
                    "matching_evidence": [],
                    "summary": result.get('summary_text', 'Farm is healthy')
                })
                
        except Exception as e:
            print(f"Error diagnosing farm {field_id}: {e}")
            import traceback
            traceback.print_exc()
            continue
    
    return {"diagnoses": all_diagnoses}


async def run_task_planner_agent(state: OrchestratorState) -> Dict[str, Any]:
    """
    Run task planner agent.
    
    Generates proposed tasks based on diagnoses and weather.
    """
    from app.AI_AGENTS.agents.task_planner.graph import task_planner_agent
    
    user_id = state['user_id']
    farm_id = state.get('farm_id')
    field_ids = state.get('selected_field_ids', [])
    planning_days = state.get('planning_horizon_days', 7)
    diagnoses = state.get('diagnoses', [])
    weather_forecast = state.get('weather_forecast', {})
    
    # Get fields if not specified
    if not field_ids and farm_id:
        fields = await farm_service.get_farm_fields(farm_id)
        field_ids = [f.id for f in fields]
    
    # Get field data
    fields_data = []
    for fid in field_ids:
        field = await farm_service.get_field_with_indices(fid)
        if field:
            fields_data.append({
                "id": field.id if hasattr(field, 'id') else field.get('id'),
                "name": field.name if hasattr(field, 'name') else field.get('name'),
                "crop_id": field.crop_id if hasattr(field, 'crop_id') else field.get('crop_id'),
                "growth_stage": field.current_growth_stage if hasattr(field, 'current_growth_stage') else field.get('growth_stage'),
                "region_id": field.region_id if hasattr(field, 'region_id') else field.get('region_id'),
                "area_hectares": field.area_hectares if hasattr(field, 'area_hectares') else field.get('area_hectares')
            })
    
    # Get existing tasks
    existing_tasks = await task_service.get_tasks_for_period(
        user_id=user_id,
        farm_id=farm_id,
        days_ahead=planning_days
    )
    
    # Build planner state
    planner_state = {
        "user_id": user_id,
        "farm_id": farm_id,
        "field_ids": field_ids,
        "planning_horizon_days": planning_days,
        "start_date": date.today(),
        "fields_data": fields_data,
        "diagnoses": diagnoses,
        "weather_forecast": weather_forecast,
        "existing_tasks": [t if isinstance(t, dict) else t.model_dump() for t in existing_tasks],
        "user_preferences": None,
        "task_candidates": [],
        "proposed_tasks": [],
        "task_schedule": {},
        "resource_requirements": {},
        "estimated_total_time": 0,
        "plan_summary": None,
        "plan_rationale": None
    }
    
    result = await task_planner_agent.ainvoke(planner_state)
    
    proposed_tasks = result.get('proposed_tasks', [])
    
    return {
        "proposed_tasks": proposed_tasks,
        "tasks_pending_confirmation": len(proposed_tasks) > 0,
        "awaiting_user_input": len(proposed_tasks) > 0
    }


async def run_advisory_agent(state: OrchestratorState) -> Dict[str, Any]:
    """
    Run advisory agent for general questions.
    
    Uses RAG to answer farmer questions, with farm/field context.
    """
    from app.AI_AGENTS.agents.advisory.graph import advisory_agent
    
    messages = state['messages']
    query = messages[-1].content if messages else ""
    farm_id = state.get('farm_id')
    
    # Get farm context
    farm_context = None
    field_context = None
    
    if farm_id:
        farm = await farm_service.get_farm(farm_id)
        if farm:
            farm_context = {
                "farm_id": farm.id,
                "farm_name": farm.farm_name,
                "crop_type": farm.crop_type,
                "region_id": farm.region_id,
                "area_hectares": farm.area_hectares
            }
            
            # Also get current indices
            fields = await farm_service.get_farm_fields(farm_id)
            if fields:
                field_data = fields[0]
                field_context = {
                    "crop": field_data.crop_id,
                    "growth_stage": field_data.current_growth_stage,
                    "region": field_data.region_id,
                    "current_indices": field_data.current_indices.model_dump() if field_data.current_indices else None
                }
    
    # If asking about farm-specific info, answer directly with LLM
    farm_info_keywords = ['crop type', 'what crop', 'growing', 'planted', 'what is on', 'what are we']
    if any(kw in query.lower() for kw in farm_info_keywords) and farm_context:
        # Direct answer about farm info
        prompt = f"""You are a helpful agricultural assistant. Answer the user's question about their farm.

Farm Information:
- Farm Name: {farm_context.get('farm_name')}
- Crop Type: {farm_context.get('crop_type') or 'Not specified'}
- Region: {farm_context.get('region_id') or 'Not specified'}
- Area: {farm_context.get('area_hectares') or 'Not specified'} hectares

User's Question: "{query}"

IMPORTANT: Respond in the same language as the user's question.
If the crop type is not specified in the database, let them know and suggest they update their farm profile.
Be helpful and concise."""

        response = await llm.ainvoke([{"role": "user", "content": prompt}])
        return {
            "response": response.content,
            "retrieved_context": farm_context,
            "workflow_complete": True
        }
    
    # For other questions, use the full advisory agent with RAG
    advisory_state = {
        "messages": messages,
        "query": query,
        "user_id": state['user_id'],
        "farm_context": farm_context,
        "field_context": field_context,
        "graph_results": None,
        "vector_results": None,
        "combined_context": None,
        "response": None,
        "sources_used": [],
        "needs_retrieval": True,
        "error": None
    }
    
    try:
        result = await advisory_agent.ainvoke(advisory_state)
        return {
            "response": result.get('response'),
            "retrieved_context": result.get('combined_context'),
            "workflow_complete": True
        }
    except Exception as e:
        # Fallback to direct LLM response if advisory agent fails
        print(f"Advisory agent error: {e}")
        prompt = f"""You are a helpful agricultural assistant. Answer this farming question:

Question: "{query}"

Farm Context: {json.dumps(farm_context) if farm_context else 'No specific farm context'}

IMPORTANT: Respond in the same language as the user's question.
Be helpful, accurate, and concise."""

        response = await llm.ainvoke([{"role": "user", "content": prompt}])
        return {
            "response": response.content,
            "retrieved_context": farm_context,
            "workflow_complete": True
        }


async def handle_task_confirmation(state: OrchestratorState) -> Dict[str, Any]:
    """
    Handle user confirmation/modification of proposed tasks.
    
    Parses user intent and either saves tasks or requests clarification.
    """
    messages = state['messages']
    user_message = messages[-1].content.lower() if messages else ""
    proposed_tasks = state.get('proposed_tasks', [])
    
    if not proposed_tasks:
        return {
            "response": "There are no pending tasks to confirm. Would you like me to generate a task plan?",
            "tasks_pending_confirmation": False,
            "workflow_complete": True
        }
    
    # Use LLM to understand confirmation intent
    confirmation_prompt = f"""Analyze the user's response to a proposed task list.

Proposed Tasks:
{json.dumps([{
    "id": t.id if hasattr(t, 'id') else t.get('id'),
    "title": t.title if hasattr(t, 'title') else t.get('title'),
    "date": str(t.scheduled_date) if hasattr(t, 'scheduled_date') else str(t.get('scheduled_date'))
} for t in proposed_tasks], indent=2)}

User's Response: "{user_message}"

Determine the user's intent. Respond with JSON only:
{{
    "action": "CONFIRM_ALL" | "REJECT_ALL" | "PARTIAL" | "CLARIFY",
    "confirmed_ids": [],
    "rejected_ids": [],
    "modifications": {{}},
    "clarification_needed": false,
    "clarification_question": ""
}}"""

    response = await llm.ainvoke([{"role": "user", "content": confirmation_prompt}])
    
    try:
        content = response.content
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0]
        elif "```" in content:
            content = content.split("```")[1].split("```")[0]
        result = json.loads(content.strip())
    except:
        result = {
            "action": "CLARIFY",
            "clarification_needed": True,
            "clarification_question": "I didn't quite understand. Would you like to confirm all tasks, reject them, or make specific changes?"
        }
    
    if result.get('clarification_needed') or result.get('action') == 'CLARIFY':
        return {
            "response": result.get('clarification_question', "Could you please clarify which tasks you'd like to confirm or modify?"),
            "awaiting_user_input": True,
            "workflow_complete": False
        }
    
    # Process the confirmation
    confirmed = []
    rejected = []
    modified = []
    
    if result['action'] == 'CONFIRM_ALL':
        for task in proposed_tasks:
            task_id = task.id if hasattr(task, 'id') else task.get('id')
            confirmed.append(task_id)
            await task_service.create_task_from_proposed(task)
    
    elif result['action'] == 'REJECT_ALL':
        for task in proposed_tasks:
            task_id = task.id if hasattr(task, 'id') else task.get('id')
            rejected.append(task_id)
    
    else:  # PARTIAL
        confirmed_ids = set(result.get('confirmed_ids', []))
        rejected_ids = set(result.get('rejected_ids', []))
        modifications = result.get('modifications', {})
        
        for task in proposed_tasks:
            task_id = task.id if hasattr(task, 'id') else task.get('id')
            
            if task_id in rejected_ids:
                rejected.append(task_id)
            elif task_id in modifications:
                mods = modifications[task_id]
                for key, value in mods.items():
                    if hasattr(task, key):
                        setattr(task, key, value)
                    elif isinstance(task, dict):
                        task[key] = value
                modified.append(task_id)
                await task_service.create_task_from_proposed(task)
            else:
                confirmed.append(task_id)
                await task_service.create_task_from_proposed(task)
    
    # Generate response
    response_parts = []
    if confirmed:
        response_parts.append(f"✓ Confirmed {len(confirmed)} task(s)")
    if modified:
        response_parts.append(f"✎ Modified and saved {len(modified)} task(s)")
    if rejected:
        response_parts.append(f"✗ Skipped {len(rejected)} task(s)")
    
    total_saved = len(confirmed) + len(modified)
    response_text = "\n".join(response_parts)
    if total_saved > 0:
        response_text += f"\n\n📅 {total_saved} task(s) have been added to your calendar."
    
    return {
        "response": response_text,
        "proposed_tasks": [],
        "tasks_pending_confirmation": False,
        "awaiting_user_input": False,
        "workflow_complete": True
    }


async def generate_response(state: OrchestratorState) -> Dict[str, Any]:
    """
    Generate final response based on intent and results.
    
    Formats results from specialist agents into user-friendly responses.
    """
    intent = state.get('current_intent')
    
    # If we already have a response, just return
    if state.get('response') and state.get('workflow_complete'):
        return {}
    
    if intent == Intent.DIAGNOSTIC or intent == Intent.FIELD_STATUS:
        response = await _generate_diagnostic_response(state)
    elif intent == Intent.TASK_PLANNING:
        response = await _generate_task_plan_response(state)
    elif intent == Intent.GREETING:
        response = await _generate_greeting_response(state)
    else:
        response = await _generate_unknown_response(state)
    
    return {
        "response": response,
        "workflow_complete": not state.get('tasks_pending_confirmation', False)
    }


async def _generate_greeting_response(state: OrchestratorState) -> str:
    """Generate a dynamic, friendly greeting response using LLM."""
    messages = state.get('messages', [])
    user_message = messages[-1].content if messages else "Hello"
    
    prompt = f"""You are a friendly agricultural AI assistant. The user just greeted you with: "{user_message}"

IMPORTANT: Detect the language of the user's message and respond in THE SAME LANGUAGE.

Respond warmly and naturally to their greeting. Then briefly mention what you can help with:
- Analyzing field health and vegetation indices
- Planning farm tasks and schedules  
- Answering questions about crop management
- Providing status updates on their fields

Guidelines:
- ALWAYS respond in the same language as the user's message
- Be conversational and friendly, not robotic
- Keep it concise (2-4 sentences)
- Use 1-2 relevant emojis
- End with an open question to encourage them to share what they need help with
- Vary your response style - don't always use bullet points"""

    response = await llm.ainvoke([{"role": "user", "content": prompt}])
    return response.content


async def _generate_unknown_response(state: OrchestratorState) -> str:
    """Generate a helpful response when intent is unclear, using LLM."""
    messages = state.get('messages', [])
    user_message = messages[-1].content if messages else ""
    
    prompt = f"""You are an agricultural AI assistant. The user said: "{user_message}"

IMPORTANT: Detect the language of the user's message and respond in THE SAME LANGUAGE.

You're not sure exactly what they need. Respond helpfully by:
1. Acknowledging their message politely
2. Asking a clarifying question OR suggesting what you can help with

Your capabilities:
- Analyze field health using vegetation indices (NDVI, EVI, etc.)
- Diagnose crop stress and problems
- Generate task plans and schedules
- Answer farming questions and best practices
- Provide field status updates

Guidelines:
- ALWAYS respond in the same language as the user's message
- Be friendly and helpful, not dismissive
- Keep response concise (2-3 sentences)
- Offer specific examples of what they could ask
- if you can't access user farm data, politely inform them
- Use 1 emoji max"""

    response = await llm.ainvoke([{"role": "user", "content": prompt}])
    return response.content


async def _generate_diagnostic_response(state: OrchestratorState) -> str:
    """Generate response for diagnostic results."""
    messages = state.get('messages', [])
    user_message = messages[-1].content if messages else ""
    diagnoses = state.get('diagnoses', [])
    
    if not diagnoses or all(d.get('severity') == 'healthy' for d in diagnoses):
        prompt = f"""The user asked (detect their language): "{user_message}"

All their fields are healthy with optimal vegetation indices. 
Generate a positive response in THE SAME LANGUAGE as the user's message.
Use a ✅ emoji and keep it brief (1-2 sentences)."""
        response = await llm.ainvoke([{"role": "user", "content": prompt}])
        return response.content
    
    issues = [d for d in diagnoses if d.get('severity') != 'healthy']
    healthy = [d for d in diagnoses if d.get('severity') == 'healthy']
    
    prompt = f"""Generate a concise diagnostic summary for a farmer.

User's original message (detect language and respond in SAME language): "{user_message}"

Fields with Issues:
{json.dumps(issues, indent=2, default=str)}

Healthy Fields: {len(healthy)}

Guidelines:
- RESPOND IN THE SAME LANGUAGE as the user's message
- always start by acknowledging the user's message
- always respond with greetings and good manners
- Start with a brief overall assessment
- For each issue, explain what was detected and recommended action
- Use emojis for status (🔴 critical, 🟠 severe, 🟡 moderate, 🟢 healthy)
- Keep it concise and actionable
- if you can't access user farm data, politely inform them
- End by offering to generate a task plan if there are actionable items"""

    response = await llm.ainvoke([{"role": "user", "content": prompt}])
    return response.content


async def _generate_task_plan_response(state: OrchestratorState) -> str:
    """Generate response for task planning."""
    messages = state.get('messages', [])
    user_message = messages[-1].content if messages else ""
    proposed_tasks = state.get('proposed_tasks', [])
    planning_days = state.get('planning_horizon_days', 7)
    
    if not proposed_tasks:
        prompt = f"""The user asked (detect their language): "{user_message}"

Their fields are in good condition with no urgent tasks needed for the next {planning_days} days.
Generate a positive response in THE SAME LANGUAGE as the user's message.
Use a 🌱 emoji and keep it brief (1-2 sentences)."""
        response = await llm.ainvoke([{"role": "user", "content": prompt}])
        return response.content
    
    # Group by date
    tasks_by_date = {}
    for task in proposed_tasks:
        task_date = str(task.scheduled_date) if hasattr(task, 'scheduled_date') else str(task.get('scheduled_date'))
        if task_date not in tasks_by_date:
            tasks_by_date[task_date] = []
        tasks_by_date[task_date].append({
            "title": task.title if hasattr(task, 'title') else task.get('title'),
            "field": task.field_name if hasattr(task, 'field_name') else task.get('field_name'),
            "priority": (task.priority.value if hasattr(task.priority, 'value') else task.priority) if hasattr(task, 'priority') else task.get('priority'),
            "rationale": task.rationale if hasattr(task, 'rationale') else task.get('rationale')
        })
    
    prompt = f"""Generate a task plan summary for farmer confirmation.

User's original message (detect language and respond in SAME language): "{user_message}"

Tasks by Date:
{json.dumps(tasks_by_date, indent=2)}

Guidelines:
- RESPOND IN THE SAME LANGUAGE as the user's message
- Present tasks organized by day
- Use priority indicators (🔴 critical, 🟠 high, 🟡 medium, 🟢 low)
- Briefly explain why each task is scheduled on that day
- End with clear options: "Confirm all", "Make changes", or "Reject"
- Keep formatting clean and scannable
- if you can't access user farm data, politely inform them
"""

    response = await llm.ainvoke([{"role": "user", "content": prompt}])
    
    result = response.content
    result += "\n\n---\n💬 **Reply with:**\n- 'Confirm all' to add these tasks\n- 'Skip [task]' to remove specific tasks\n- 'Move [task] to [day]' to reschedule"
    
    return result
