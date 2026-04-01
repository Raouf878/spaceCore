"""
API Router — V2
================
FastAPI routes for the V2 agent system.

Endpoints:
  POST /v2/chat          — main chat endpoint (sync)
  WS   /v2/chat/ws/{id}  — streaming chat (websocket)
  POST /v2/diagnose      — direct diagnostic
  GET  /v2/health        — health check
  GET  /v2/skills        — list available skills
"""

from typing import Dict, Any
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from starlette.websockets import WebSocketState
import json
import uuid
import logging
import asyncio

from app.AI_AGENTS_V2.api.deps import get_current_user, get_ws_user
from app.AI_AGENTS_V2.agents.orchestrator import orchestrator
from app.AI_AGENTS_V2.skills.loader import skill_loader
from app.AI_AGENTS_V2.graph_db.client import neo4j_client
from app.AI_AGENTS_V2.models.messages import (
    ChatRequest,
    ChatResponse,
    DiagnoseRequest,
    DiagnoseResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v2", tags=["AI Agents V2"])


# ═════════════════════════════════════════════════════════════════════════
# HEALTH CHECK
# ═════════════════════════════════════════════════════════════════════════

@router.get("/health")
async def health():
    """Health check for the V2 agent system."""
    neo4j_ok = False
    try:
        neo4j_ok = await neo4j_client.verify_connection()
    except Exception:
        pass

    status = "ok" if neo4j_ok else "degraded"
    status_code = 200 if neo4j_ok else 503

    return JSONResponse(
        status_code=status_code,
        content={
            "status": status,
            "version": "2.0",
            "neo4j_connected": neo4j_ok,
        },
    )


# ═════════════════════════════════════════════════════════════════════════
# CHAT — Synchronous
# ═════════════════════════════════════════════════════════════════════════

@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    user: Dict = Depends(get_current_user),
):
    """
    Main chat endpoint.

    Receives a message, classifies intent, and runs the appropriate agent.
    Returns the full response including diagnoses and interventions.
    """
    # Override user_id with authenticated user
    request.user_id = user["id"]

    try:
        response = await orchestrator.process(request)
        return response
    except Exception as e:
        logger.error(f"Chat error: {e}", exc_info=True)
        return ChatResponse(
            response=f"I encountered an error processing your request. Please try again.",
            intent="error",
            thread_id=request.thread_id or str(uuid.uuid4()),
            metadata={"error": str(e)},
        )


# ═════════════════════════════════════════════════════════════════════════
# CHAT — WebSocket (Streaming)
# ═════════════════════════════════════════════════════════════════════════

@router.websocket("/chat/ws/{thread_id}")
async def chat_ws(websocket: WebSocket, thread_id: str):
    """
    Streaming chat via WebSocket.

    Protocol:
    1. Client connects with ?token=xxx
    2. Client sends: {"message": "...", "farm_id": "...", ...}
    3. Server sends chunks: {"type": "chunk", "content": "..."}
    4. Server sends final: {"type": "complete", "data": {...}}
    """
    user = await get_ws_user(websocket)
    if not user:
        await websocket.close(code=4001, reason="Authentication required")
        return

    await websocket.accept()
    logger.info(f"WebSocket connected: thread={thread_id}, user={user['id']}")

    conversation_history = []

    try:
        while True:
            # Receive message
            raw = await websocket.receive_text()
            data = json.loads(raw)

            message = data.get("message", "")
            if not message:
                continue

            # Track conversation
            conversation_history.append({"role": "user", "content": message})

            # Build request
            request = ChatRequest(
                message=message,
                user_id=user["id"],
                farm_id=data.get("farm_id"),
                thread_id=thread_id,
                custom_skill=data.get("custom_skill"),
                metadata={"conversation_history": conversation_history},
            )

            # Send typing indicator
            await websocket.send_json({"type": "start", "intent": "processing"})

            # Process — run agent as background task and send keepalives every 8s
            # so the client (and any proxy) doesn't close the idle connection
            try:
                process_task = asyncio.create_task(orchestrator.process(request))
                client_disconnected = False

                while not process_task.done():
                    await asyncio.sleep(8)
                    if not process_task.done():
                        if websocket.client_state != WebSocketState.CONNECTED:
                            process_task.cancel()
                            client_disconnected = True
                            break
                        try:
                            await websocket.send_json({"type": "keepalive"})
                        except Exception:
                            process_task.cancel()
                            client_disconnected = True
                            break

                if client_disconnected:
                    logger.info(f"Client disconnected mid-flight: thread={thread_id}")
                    try:
                        await process_task  # let cancellation propagate cleanly
                    except (asyncio.CancelledError, Exception):
                        pass
                    continue

                response = process_task.result()

                # Client may have disconnected while we processed — check before sending
                if websocket.client_state != WebSocketState.CONNECTED:
                    logger.info(f"Client disconnected before response could be sent: thread={thread_id}")
                    continue

                # Send intent
                await websocket.send_json({
                    "type": "intent",
                    "intent": response.intent,
                })

                # Send response in chunks for streaming feel
                text = response.response
                chunk_size = 50  # characters per chunk
                for i in range(0, len(text), chunk_size):
                    chunk = text[i:i + chunk_size]
                    await websocket.send_json({
                        "type": "chunk",
                        "content": chunk,
                    })
                    await asyncio.sleep(0.02)  # small delay for streaming effect

                # Send complete with full data
                await websocket.send_json({
                    "type": "complete",
                    "data": response.model_dump(),
                })

                # Track assistant response
                conversation_history.append({
                    "role": "assistant",
                    "content": response.response,
                })

            except (WebSocketDisconnect, RuntimeError) as e:
                # Client closed connection during processing — not an error
                logger.info(f"Client disconnected during processing: thread={thread_id}")
            except Exception as e:
                logger.error(f"WS processing error: {e}", exc_info=True)
                try:
                    await websocket.send_json({"type": "error", "message": str(e)})
                except Exception:
                    pass  # client already gone

    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected: thread={thread_id}")
    except Exception as e:
        logger.error(f"WebSocket error: {e}", exc_info=True)
        try:
            await websocket.close(code=1011, reason="Internal error")
        except Exception:
            pass


# ═════════════════════════════════════════════════════════════════════════
# DIRECT DIAGNOSTIC
# ═════════════════════════════════════════════════════════════════════════

@router.post("/diagnose", response_model=DiagnoseResponse)
async def diagnose(
    request: DiagnoseRequest,
    user: Dict = Depends(get_current_user),
):
    """
    Run diagnostic analysis directly (no chat).
    Returns structured diagnostic results for the farm.
    """
    chat_request = ChatRequest(
        message=f"Run a complete diagnostic analysis for farm {request.farm_id}",
        user_id=user["id"],
        farm_id=request.farm_id,
    )

    response = await orchestrator.process(chat_request)

    return DiagnoseResponse(
        results=[{
            "diagnoses": [d.model_dump() for d in response.diagnoses],
            "interventions": [i.model_dump() for i in response.interventions],
        }] if response.diagnoses else [],
        summary=response.response,
        overall_severity=response.overall_severity or "unknown",
    )


# ═════════════════════════════════════════════════════════════════════════
# SKILLS
# ═════════════════════════════════════════════════════════════════════════

@router.get("/skills")
async def list_skills(user: Dict = Depends(get_current_user)):
    """List all available skills."""
    return {"skills": skill_loader.list_skills()}
