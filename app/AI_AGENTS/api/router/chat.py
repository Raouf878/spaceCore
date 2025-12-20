"""
Chat API Routes
===============
Endpoints for conversational AI interactions.
"""

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime
import json

from langchain_core.messages import HumanMessage

from app.AI_AGENTS.api.dependency import get_current_user, get_current_user_ws
from app.AI_AGENTS.agents.orchestrator.graph import orchestrator_graph
from app.AI_AGENTS.agents.orchestrator.state import OrchestratorState, Intent
from app.AI_AGENTS.models.user import User

router = APIRouter()


class ChatMessage(BaseModel):
    """Chat message request."""
    message: str
    farm_id: Optional[str] = None
    field_ids: Optional[List[str]] = None
    thread_id: Optional[str] = None
    planning_horizon_days: Optional[int] = 7


class ChatResponse(BaseModel):
    """Chat response."""
    response: str
    intent: str
    proposed_tasks: Optional[List[Dict[str, Any]]] = None
    diagnoses: Optional[List[Dict[str, Any]]] = None
    awaiting_confirmation: bool = False
    thread_id: str


@router.post("/", response_model=ChatResponse)
async def chat(
    request: ChatMessage,
    current_user: User = Depends(get_current_user)
) -> ChatResponse:
    """
    Send a chat message and get a response.
    
    This runs the full orchestrator agent which:
    1. Classifies intent
    2. Routes to specialist agents
    3. Returns comprehensive response
    
    For real-time streaming, use the WebSocket endpoint.
    """
    # Generate thread ID for conversation continuity
    thread_id = request.thread_id or f"chat_{current_user.id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    
    # Build initial state
    initial_state: OrchestratorState = {
        "messages": [HumanMessage(content=request.message)],
        "user_id": current_user.id,
        "farm_id": request.farm_id or current_user.default_farm_id,
        "selected_field_ids": request.field_ids,
        "current_intent": None,
        "intent_confidence": 0.0,
        "planning_horizon_days": request.planning_horizon_days or 7,
        "proposed_tasks": [],
        "tasks_pending_confirmation": False,
        "diagnoses": [],
        "retrieved_context": None,
        "graph_context": None,
        "weather_forecast": None,
        "response": None,
        "needs_clarification": False,
        "clarification_question": None,
        "awaiting_user_input": False,
        "workflow_complete": False,
        "error": None
    }
    
    config = {"configurable": {"thread_id": thread_id}}
    
    try:
        result = await orchestrator_graph.ainvoke(initial_state, config)
        
        # Format proposed tasks if present
        proposed_tasks = None
        if result.get('proposed_tasks'):
            proposed_tasks = [
                t.model_dump() if hasattr(t, 'model_dump') else t
                for t in result['proposed_tasks']
            ]
        
        return ChatResponse(
            response=result.get('response', "I couldn't process that request."),
            intent=result.get('current_intent', Intent.UNKNOWN).value if result.get('current_intent') else "unknown",
            proposed_tasks=proposed_tasks,
            diagnoses=result.get('diagnoses'),
            awaiting_confirmation=result.get('tasks_pending_confirmation', False),
            thread_id=thread_id
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.websocket("/ws/{thread_id}")
async def chat_websocket(
    websocket: WebSocket,
    thread_id: str
):
    """
    WebSocket endpoint for real-time chat with streaming.
    
    Protocol:
    1. Client connects and sends auth message: {"token": "..."}
    2. Server responds with: {"status": "connected", "thread_id": "..."}
    3. Client sends messages: {"message": "...", "farm_id": "...", "field_ids": [...]}
    4. Server streams responses:
       - {"type": "start"} - Processing started
       - {"type": "intent", "intent": "..."} - Intent classified
       - {"type": "chunk", "content": "..."} - Response chunk
       - {"type": "complete", "response": "...", ...} - Final response
       - {"type": "error", "message": "..."} - Error occurred
    """
    await websocket.accept()
    
    try:
        # Step 1: Authenticate
        auth_message = await websocket.receive_json()
        token = auth_message.get('token')
        
        current_user = await get_current_user_ws(token)
        
        if not current_user:
            await websocket.send_json({"type": "error", "message": "Authentication failed"})
            await websocket.close()
            return
        
        await websocket.send_json({"status": "connected", "thread_id": thread_id})
        
        # Step 2: Message loop
        while True:
            # Receive message
            data = await websocket.receive_json()
            message = data.get('message', '')
            farm_id = data.get('farm_id', current_user.default_farm_id)
            field_ids = data.get('field_ids')
            planning_days = data.get('planning_horizon_days', 7)
            
            # Build state
            initial_state: OrchestratorState = {
                "messages": [HumanMessage(content=message)],
                "user_id": current_user.id,
                "farm_id": farm_id,
                "selected_field_ids": field_ids,
                "current_intent": None,
                "intent_confidence": 0.0,
                "planning_horizon_days": planning_days,
                "proposed_tasks": [],
                "tasks_pending_confirmation": False,
                "diagnoses": [],
                "retrieved_context": None,
                "graph_context": None,
                "weather_forecast": None,
                "response": None,
                "needs_clarification": False,
                "clarification_question": None,
                "awaiting_user_input": False,
                "workflow_complete": False,
                "error": None
            }
            
            config = {"configurable": {"thread_id": thread_id}}
            
            # Stream response
            await websocket.send_json({"type": "start"})
            
            try:
                async for event in orchestrator_graph.astream(initial_state, config):
                    # Send intermediate events
                    if "classify_intent" in event:
                        intent = event["classify_intent"].get("current_intent")
                        if intent:
                            await websocket.send_json({
                                "type": "intent",
                                "intent": intent.value if hasattr(intent, 'value') else str(intent)
                            })
                    
                    if "run_diagnostic" in event:
                        diagnoses = event["run_diagnostic"].get("diagnoses", [])
                        if diagnoses:
                            await websocket.send_json({
                                "type": "diagnostics",
                                "count": len(diagnoses)
                            })
                
                # Get final state
                final_state = await orchestrator_graph.aget_state(config)
                state_values = final_state.values
                
                response = state_values.get("response", "")
                
                # Stream response in chunks for typing effect
                chunk_size = 50
                for i in range(0, len(response), chunk_size):
                    await websocket.send_json({
                        "type": "chunk",
                        "content": response[i:i + chunk_size]
                    })
                
                # Send completion
                proposed_tasks = state_values.get("proposed_tasks", [])
                await websocket.send_json({
                    "type": "complete",
                    "response": response,
                    "proposed_tasks": [
                        t.model_dump() if hasattr(t, 'model_dump') else t
                        for t in proposed_tasks
                    ] if proposed_tasks else None,
                    "diagnoses": state_values.get("diagnoses"),
                    "awaiting_confirmation": state_values.get("tasks_pending_confirmation", False)
                })
                
            except Exception as e:
                await websocket.send_json({"type": "error", "message": str(e)})
    
    except WebSocketDisconnect:
        pass
    except Exception as e:
        try:
            await websocket.send_json({"type": "error", "message": str(e)})
        except:
            pass
        await websocket.close()


@router.post("/diagnose")
async def diagnose_fields(
    farm_id: str,
    field_ids: Optional[List[str]] = None,
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Direct diagnostic endpoint without chat.
    
    Runs diagnostic agent and returns results.
    """
    # Generate thread ID for the diagnostic session
    thread_id = f"diagnose_{current_user.id}_{farm_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    
    initial_state: OrchestratorState = {
        "messages": [HumanMessage(content="Analyze my fields")],
        "user_id": current_user.id,
        "farm_id": farm_id,
        "selected_field_ids": field_ids,
        "current_intent": Intent.DIAGNOSTIC,
        "intent_confidence": 1.0,
        "planning_horizon_days": None,
        "proposed_tasks": [],
        "tasks_pending_confirmation": False,
        "diagnoses": [],
        "retrieved_context": None,
        "graph_context": None,
        "weather_forecast": None,
        "response": None,
        "needs_clarification": False,
        "clarification_question": None,
        "awaiting_user_input": False,
        "workflow_complete": False,
        "error": None
    }
    
    config = {"configurable": {"thread_id": thread_id}}
    
    try:
        result = await orchestrator_graph.ainvoke(initial_state, config)
        
        return {
            "diagnoses": result.get('diagnoses', []),
            "summary": result.get('response')
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
