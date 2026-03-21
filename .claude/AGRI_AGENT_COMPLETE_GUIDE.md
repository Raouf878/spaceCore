# Agriculture AI Agent — Complete Production Guide
> Built from reverse-engineering OpenClaw + LangGraph best practices
> Hosted on Railway

---

## TABLE OF CONTENTS

1. [Architecture Overview](#1-architecture-overview)
2. [Tech Stack Decision](#2-tech-stack-decision)
3. [Agent Design with LangGraph](#3-agent-design-with-langgraph)
4. [Skills System](#4-skills-system)
5. [Memory & State Management](#5-memory--state-management)
6. [Alert Workflows with React Flow](#6-alert-workflows-with-react-flow)
7. [Design Patterns Used](#7-design-patterns-used)
8. [Production Infrastructure on Railway](#8-production-infrastructure-on-railway)

---

## 1. ARCHITECTURE OVERVIEW

```
Farmer (WhatsApp / Web / Telegram)
        │
        ▼
   [API Gateway]          FastAPI — routes messages to agent
        │
        ├──────────────────────────────────┐
        ▼                                  ▼
  [Agriculture Agent]              [Workflow Engine]
  LangGraph StateGraph             APScheduler + condition
  (diagnose, advise,               evaluator (NDVI alerts,
   recommend, plan)                soil moisture, weather)
        │                                  │
        ├── Tools                          ├── Alert cooldown
        │   ├── identify_plant_disease    ├── WhatsApp delivery
        │   │   └── Plant.id API          └── alert_events log
        │   ├── get_soil_analysis
        │   ├── get_weather_forecast
        │   ├── get_ndvi
        │   ├── get_commodity_prices
        │   ├── recommend_fertilizer
        │   ├── save_memory
        │   └── load_skill
        │
        ├── Skills (markdown files)
        │   ├── crop_disease.md
        │   ├── soil_analysis.md
        │   ├── irrigation.md
        │   └── market_prices.md
        │
        └── Memory (3 layers)
            ├── In-session (checkpointer)
            ├── Cross-session (SQLite structured)
            └── Semantic search (embeddings)

[PostgreSQL]    [Redis]    [SQLite / pgvector]
  workflows      queues      memory store
  alerts         sessions
  users
```

---

## 2. TECH STACK DECISION

### Use LangGraph Core — NOT the DeepAgent template

| Option | Verdict | Reason |
|--------|---------|--------|
| LangGraph StateGraph | ✅ Use this | Gives checkpointing, streaming, human-in-the-loop for free |
| LangGraph DeepAgent template | ❌ Skip | Built for open-ended web research — wrong fit for ag-specific tools |
| Build from scratch | ❌ Unnecessary | You'd spend weeks rebuilding checkpointing, sessions, streaming |

```
Use LangGraph's low-level StateGraph API.
Skip the DeepAgent template entirely.
Add your own nodes + tools for agriculture.
```

### Full Stack

```
Backend:       Python + FastAPI
Agent:         LangGraph + Claude claude-opus-4-6 (or claude-sonnet-4-6 for cost)
Vision AI:     Plant.id API  ← specialized plant disease model (web.plant.id)
DB:            PostgreSQL (Railway plugin)
Cache:         Redis (Railway plugin)
Scheduler:     APScheduler (runs inside the same FastAPI process to start)
WhatsApp:      Meta Cloud API or Twilio
Frontend:      React + React Flow (workflow builder)
Hosting:       Railway
```

---

## 3. AGENT DESIGN WITH LANGGRAPH

### State Definition

```python
# src/agent/state.py
from typing import TypedDict, Annotated, List
import operator

class AgricultureState(TypedDict):
    messages: Annotated[List, operator.add]  # full conversation history
    user_id: str
    farmer_profile: dict | None              # loaded at session start
    query: str
    domain: str                              # crop_disease | soil | irrigation | market
    skill_loaded: str                        # which skill was read
    error: str | None
    retry_count: int                         # max 3
    spawn_depth: int                         # subagent depth limit (max 5)
```

### The Agent Graph

```python
# src/agent/graph.py
from langgraph.graph import StateGraph, END
from langgraph.prebuilt import ToolNode
from langgraph.checkpoint.postgres import PostgresSaver
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage, SystemMessage

from .state import AgricultureState
from .tools import all_tools
from .nodes import router_node, agent_node, error_handler_node
from .memory import load_user_context_node

model = ChatAnthropic(model="claude-opus-4-6").bind_tools(all_tools)


def should_continue(state: AgricultureState) -> str:
    last = state["messages"][-1]
    if isinstance(last, AIMessage) and last.tool_calls:
        return "tools"
    if state.get("error"):
        return "error_handler"
    return END


def after_error(state: AgricultureState) -> str:
    if state.get("error") == "max_retries":
        return END
    return "agent"


def build_graph(checkpointer):
    graph = StateGraph(AgricultureState)

    graph.add_node("load_context", load_user_context_node)
    graph.add_node("router", router_node)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", ToolNode(all_tools))
    graph.add_node("error_handler", error_handler_node)

    graph.set_entry_point("load_context")
    graph.add_edge("load_context", "router")
    graph.add_edge("router", "agent")

    graph.add_conditional_edges(
        "agent",
        should_continue,
        {"tools": "tools", "error_handler": "error_handler", END: END}
    )

    graph.add_edge("tools", "agent")

    graph.add_conditional_edges(
        "error_handler",
        after_error,
        {"agent": "agent", END: END}
    )

    return graph.compile(checkpointer=checkpointer)
```

### Nodes

```python
# src/agent/nodes.py
from langchain_core.messages import SystemMessage
from langchain_anthropic import ChatAnthropic
from .state import AgricultureState
from .tools import all_tools

model = ChatAnthropic(model="claude-opus-4-6").bind_tools(all_tools)


def load_user_context_node(state: AgricultureState) -> AgricultureState:
    """Load farmer profile before agent runs — runs once per session start."""
    from .memory import load_profile
    profile = load_profile(state["user_id"])
    return {"farmer_profile": profile}


def router_node(state: AgricultureState) -> AgricultureState:
    """Classify query domain so agent picks the right skill."""
    q = state["query"].lower()
    if any(w in q for w in ["disease", "pest", "leaf", "spot", "blight", "rust", "mold"]):
        domain = "crop_disease"
    elif any(w in q for w in ["soil", "ph", "nitrogen", "fertilizer", "npk", "compost"]):
        domain = "soil_analysis"
    elif any(w in q for w in ["water", "irrigat", "rain", "moisture", "drought"]):
        domain = "irrigation"
    elif any(w in q for w in ["price", "market", "sell", "commodity", "export"]):
        domain = "market"
    else:
        domain = "general"
    return {"domain": domain}


def agent_node(state: AgricultureState) -> AgricultureState:
    """Main LLM node — injects farmer profile into system prompt."""
    profile = state.get("farmer_profile")

    if profile:
        profile_section = f"""
## Farmer Profile (DO NOT ask for info already listed here)
- Location: {profile.get('location', 'unknown')}
- Farm size: {profile.get('total_area_ha', '?')} ha
- Crops: {', '.join(profile.get('crops', []))}
- Soil: {profile.get('soil_type', '?')}, pH {profile.get('soil_ph', '?')}
- Irrigation: {profile.get('irrigation_type', '?')}
- Language preference: {profile.get('language', 'ar')}
"""
    else:
        profile_section = """
## New User — No profile yet
Collect: location, farm size, crops grown, soil type, irrigation method.
Use save_memory() after learning each detail.
"""

    system = f"""You are an expert agricultural advisor specializing in North African farming.
{profile_section}
## Instructions
1. Use load_skill() first to load domain-specific instructions for your task.
2. Use the appropriate tools to gather data before recommending.
3. Always save new information the user shares using save_memory().
4. Recommendations must be specific: quantities, timing, product names.
5. Reply in the farmer's language preference when known.
"""
    messages = [SystemMessage(content=system)] + state["messages"]
    response = model.invoke(messages)
    return {"messages": [response]}


def error_handler_node(state: AgricultureState) -> AgricultureState:
    """Retry logic — like OpenClaw's run.js overflow/auth error handling."""
    retry = state.get("retry_count", 0) + 1
    if retry >= 3:
        return {"error": "max_retries", "retry_count": retry}
    return {"retry_count": retry, "error": None}
```

### Tools

```python
# src/agent/tools.py
from langchain_core.tools import tool
import httpx, json, os
from pathlib import Path

# ── Domain knowledge (Skills pattern from OpenClaw) ─────────────────────

SKILLS_DIR = Path(__file__).parent.parent / "skills"

@tool
def load_skill(skill_name: str) -> str:
    """
    Load domain-specific instructions before tackling a task.
    Available: crop_disease, soil_analysis, irrigation, market_prices, pest_control
    Always call this first when entering a new domain.
    """
    skill_file = SKILLS_DIR / f"{skill_name}.md"
    if skill_file.exists():
        return skill_file.read_text()
    return f"Skill '{skill_name}' not found. Available: {[f.stem for f in SKILLS_DIR.glob('*.md')]}"


# ── Plant.id Vision Tool ─────────────────────────────────────────────────
# Docs: https://plant.id/docs  |  Pricing: ~$20/month for 500 calls
# Sign up at web.plant.id → get API key → set PLANT_ID_API_KEY env var

@tool
async def identify_plant_disease(image_base64: str) -> dict:
    """
    Identify plant disease, pest, or nutrient deficiency from a leaf/plant image.
    Uses Plant.id specialist model trained on millions of plant disease images.
    Returns: disease name, confidence %, severity, chemical + organic treatments.
    Always call this when the user sends a crop photo — do NOT guess from text alone.
    image_base64: base64-encoded image string (JPEG or PNG).
    """
    import httpx, os

    api_key = os.getenv("PLANT_ID_API_KEY")
    if not api_key:
        return {"error": "PLANT_ID_API_KEY not configured"}

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            "https://plant.id/api/v3/health_assessment",
            headers={
                "Api-Key": api_key,
                "Content-Type": "application/json"
            },
            json={
                "images": [image_base64],
                "similar_images": True,
                "health": "all",
                "language": "en"
            }
        )
        resp.raise_for_status()
        data = resp.json()

    assessment = data.get("health_assessment", {})
    is_healthy = assessment.get("is_healthy", {}).get("binary", True)

    if is_healthy:
        return {
            "healthy": True,
            "confidence": round(assessment.get("is_healthy", {}).get("probability", 1.0) * 100, 1),
            "message": "Plant appears healthy. No disease detected."
        }

    diseases = assessment.get("diseases", [])
    if not diseases:
        return {"healthy": True, "message": "No disease detected."}

    top = diseases[0]
    return {
        "healthy": False,
        "disease": top["name"],
        "confidence": round(top["probability"] * 100, 1),
        "description": top.get("description", ""),
        "severity": _map_severity(top["probability"]),
        "treatment": {
            "chemical": top.get("treatment", {}).get("chemical", []),
            "organic": top.get("treatment", {}).get("biological", []),
            "prevention": top.get("treatment", {}).get("prevention", []),
        },
        "spread_risk": top.get("classification", {}).get("spread", "unknown"),
        "other_candidates": [
            {
                "disease": d["name"],
                "confidence": round(d["probability"] * 100, 1)
            }
            for d in diseases[1:3]   # show top 3 total
        ]
    }


def _map_severity(probability: float) -> str:
    """Map Plant.id confidence to agronomic severity label."""
    if probability >= 0.85:
        return "high — act within 24–48h"
    if probability >= 0.60:
        return "moderate — monitor closely, treat this week"
    if probability >= 0.40:
        return "low — take a clearer photo or consult agronomist"
    return "uncertain — photo quality may be insufficient"


# ── Agriculture-specific tools ───────────────────────────────────────────


@tool
def get_soil_analysis(field_id: str) -> dict:
    """Get soil NPK, pH, and micronutrient readings for a field."""
    # Call your soil lab API or IoT sensor API
    return {"pH": 6.8, "N": 42, "P": 31, "K": 175, "organic_matter": 2.8}


@tool
def get_weather_forecast(location: str, days: int = 7) -> dict:
    """Get weather forecast for irrigation and pest risk planning."""
    api_key = os.getenv("OPENWEATHER_API_KEY")
    # Call OpenWeatherMap or similar
    return {"location": location, "forecast": []}


@tool
def get_ndvi(field_id: str) -> dict:
    """Get current vegetation index (NDVI) for a field from satellite data."""
    # Call Sentinel Hub, Planet, or similar satellite API
    return {"field_id": field_id, "ndvi": 0.62, "date": "2026-03-17", "status": "moderate"}


@tool
def get_commodity_prices(crop: str) -> dict:
    """Get current commodity prices for a crop."""
    return {"crop": crop, "price_dzd_per_qx": 4500, "trend": "stable"}


@tool
def recommend_fertilizer(soil_data: dict, crop: str, area_ha: float) -> dict:
    """Calculate fertilizer recommendations based on soil analysis."""
    return {
        "urea_kg": round(120 * area_ha, 1),
        "dap_kg": round(80 * area_ha, 1),
        "mop_kg": round(60 * area_ha, 1),
        "application_timing": "split: 30% at sowing, 70% at tillering"
    }


# ── Memory tools ────────────────────────────────────────────────────────

@tool
def save_memory(user_id: str, category: str, key: str, value: str) -> str:
    """
    Save important user information for future sessions.
    category: farm_profile | diagnosis_history | preference | field_data
    Examples: save location, crop types, soil pH, past disease treatments.
    """
    from .memory import save_to_db
    save_to_db(user_id, category, key, value)
    return f"Saved: {key}"


@tool
def recall_memory(user_id: str, category: str = None) -> str:
    """Retrieve stored information about a user. Filter by category if needed."""
    from .memory import recall_from_db
    return recall_from_db(user_id, category)


@tool
def search_diagnosis_history(user_id: str, crop: str) -> str:
    """Search past disease diagnoses for a specific crop."""
    from .memory import search_diagnoses
    return search_diagnoses(user_id, crop)


all_tools = [
    load_skill,
    identify_plant_disease,   # Plant.id specialist model
    get_soil_analysis,
    get_weather_forecast,
    get_ndvi,
    get_commodity_prices,
    recommend_fertilizer,
    save_memory,
    recall_memory,
    search_diagnosis_history,
]
```

### Skills Directory

```
skills/
  crop_disease.md        ← disease identification, severity scale, treatments
  soil_analysis.md       ← NPK interpretation, pH ranges per crop, deficiency signs
  irrigation.md          ← ET calculation, scheduling, water stress indicators
  market_prices.md       ← price sources, export regulations, timing strategies
  pest_control.md        ← IPM approach, economic thresholds, organic options
```

Example `skills/crop_disease.md`:
```markdown
# Crop Disease Detection Skill

## Process
1. If the user sent a photo: call identify_plant_disease(image_base64) immediately
   - The image_base64 is passed to you in the message context — use it directly
   - Do NOT ask the user for it again if already provided
2. If no photo: ask for one ("Please send a clear photo of the affected leaf")
3. Cross-reference diagnosis with weather risk: call get_weather_forecast()
   - High humidity + warm temp → fungal disease more likely
4. If confidence < 40%: tell farmer the photo may be unclear, ask for a better one

## Interpreting Plant.id Results
- confidence > 85%: high certainty, proceed with treatment recommendation
- confidence 60–85%: likely diagnosis, recommend treatment but suggest lab confirmation
- confidence < 60%: uncertain, mention top 2 candidates, advise agronomist visit

## Severity → Action Mapping
- high (act 24–48h): apply fungicide/pesticide immediately
- moderate (this week): schedule treatment, increase monitoring
- low/uncertain: take another photo, consult local agronomist

## Common Diseases by Crop (context for your response)
### Wheat
- Yellow rust: yellow stripes on leaves — spreads fast in cool humid conditions
- Septoria blotch: brown blotches with yellow halo — starts lower leaves
- Powdery mildew: white powder — worse in dry conditions with morning dew

### Tomato
- Early blight: dark spots with concentric rings — treat with mancozeb
- Late blight: water-soaked lesions — emergency treatment needed
- Leaf curl virus: transmitted by whitefly — no cure, remove plant

## Response Format
Always include:
- Disease name in Arabic (and French if farmer is Algerian)
- Plant.id confidence score
- Severity and how many days before economic loss
- Treatment: product name + dose per hectare + timing
- Organic alternative if available
- Prevention for next season
- "Call an agronomist" if confidence < 60% or disease is viral
```

---

## 4. MEMORY & STATE MANAGEMENT

### 3-Layer Memory Stack

```
Layer 1: In-session (automatic)
  → LangGraph checkpointer per thread_id
  → Agent remembers the whole conversation
  → Dies when thread ends

Layer 2: Cross-session structured (explicit)
  → SQLite / PostgreSQL key-value store
  → Agent writes via save_memory() tool
  → Loaded into system prompt at session start

Layer 3: Semantic search (production only)
  → Vector embeddings of past sessions
  → search_memory() tool for "what did this farmer ask before?"
  → Add when you have 10+ messages per user
```

### Memory Schema

```sql
CREATE TABLE memories (
  id          SERIAL PRIMARY KEY,
  user_id     TEXT NOT NULL,
  category    TEXT NOT NULL,   -- farm_profile | diagnosis_history | preference
  key         TEXT NOT NULL,
  value       TEXT NOT NULL,
  created_at  TIMESTAMPTZ DEFAULT now(),
  updated_at  TIMESTAMPTZ DEFAULT now(),
  UNIQUE (user_id, key)
);

CREATE INDEX idx_memories_user ON memories(user_id);
CREATE INDEX idx_memories_category ON memories(user_id, category);
```

### Memory Implementation

```python
# src/agent/memory.py
import sqlite3, json
from datetime import datetime
from dataclasses import dataclass, asdict

DB_PATH = "memory.db"

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL, category TEXT NOT NULL,
            key TEXT NOT NULL, value TEXT NOT NULL,
            created_at TEXT, updated_at TEXT,
            UNIQUE(user_id, key)
        )
    """)
    return conn


def save_to_db(user_id: str, category: str, key: str, value: str):
    now = datetime.now().isoformat()
    conn = get_conn()
    conn.execute("""
        INSERT INTO memories (user_id, category, key, value, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id, key) DO UPDATE SET value=?, updated_at=?
    """, (user_id, category, key, value, now, now, value, now))
    conn.commit()


def recall_from_db(user_id: str, category: str = None) -> str:
    conn = get_conn()
    if category:
        rows = conn.execute(
            "SELECT category, key, value FROM memories WHERE user_id=? AND category=? ORDER BY updated_at DESC",
            (user_id, category)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT category, key, value FROM memories WHERE user_id=? ORDER BY category, updated_at DESC",
            (user_id,)
        ).fetchall()
    if not rows:
        return "No stored information found."
    return json.dumps([dict(r) for r in rows], ensure_ascii=False, indent=2)


@dataclass
class FarmerProfile:
    user_id: str
    name: str = ""
    location: str = ""
    total_area_ha: float = 0
    crops: list = None
    soil_type: str = ""
    soil_ph: float = 0
    irrigation_type: str = ""
    language: str = "ar"

    def __post_init__(self):
        if self.crops is None:
            self.crops = []


def load_profile(user_id: str) -> dict | None:
    conn = get_conn()
    row = conn.execute(
        "SELECT value FROM memories WHERE user_id=? AND key='farmer_profile'",
        (user_id,)
    ).fetchone()
    if row:
        return json.loads(row["value"])
    # Try to build profile from individual memories
    rows = conn.execute(
        "SELECT key, value FROM memories WHERE user_id=? AND category='farm_profile'",
        (user_id,)
    ).fetchall()
    if rows:
        return {r["key"]: r["value"] for r in rows}
    return None
```

---

## 5. ALERT WORKFLOWS WITH REACT FLOW

### Node Types for React Flow

```typescript
// frontend/src/workflow/node-types.ts

export type TriggerNode = {
  id: string;
  type: "trigger";
  data: {
    kind: "cron";
    schedule: string;   // "*/30 * * * *"
    label: string;      // "Every 30 minutes"
  };
};

export type ConditionNode = {
  id: string;
  type: "condition";
  data: {
    metric: "ndvi" | "soil_moisture" | "temperature" | "rainfall" | "pest_risk";
    field_id: string;
    operator: "<" | ">" | "<=" | ">=" | "==" | "changed_by";
    threshold: number;
    cooldown_hours: number;   // default 4
  };
};

export type ActionNode = {
  id: string;
  type: "action";
  data: {
    channel: "whatsapp" | "sms" | "email" | "telegram";
    to: string;
    message_template: string;   // "⚠️ NDVI at {{field_name}}: {{value}}"
    use_ai_message: boolean;    // let the agent write the message
  };
};

export type DelayNode = {
  id: string;
  type: "delay";
  data: { hours: number };
};

export type WorkflowDefinition = {
  id: string;
  user_id: string;
  name: string;
  enabled: boolean;
  nodes: (TriggerNode | ConditionNode | ActionNode | DelayNode)[];
  edges: {
    source: string;
    target: string;
    condition?: "true" | "false";
  }[];
};
```

### Save Workflow from React Flow

```typescript
// frontend/src/workflow/WorkflowBuilder.tsx
import ReactFlow, { useReactFlow } from 'reactflow';

const WorkflowBuilder = ({ workflowId }: { workflowId: string }) => {
  const { getNodes, getEdges } = useReactFlow();

  const handleSave = async () => {
    const workflow: WorkflowDefinition = {
      id: workflowId,
      user_id: currentUser.id,
      name: workflowName,
      enabled: true,
      nodes: getNodes().map(n => ({ id: n.id, type: n.type, data: n.data })),
      edges: getEdges().map(e => ({
        source: e.source,
        target: e.target,
        condition: e.label as "true" | "false"
      }))
    };

    await fetch('/api/workflows', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(workflow)
    });
  };

  return (
    <ReactFlow
      nodeTypes={customNodeTypes}
      onNodesChange={...}
      onEdgesChange={...}
    >
      <button onClick={handleSave}>Save Workflow</button>
    </ReactFlow>
  );
};
```

### Workflow Evaluation Engine (Backend)

```python
# src/workflows/evaluator.py
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from datetime import datetime, timedelta
import asyncio, json

scheduler = AsyncIOScheduler()

@scheduler.scheduled_job("interval", minutes=5)
async def evaluate_all_workflows():
    workflows = db.fetch("SELECT * FROM workflows WHERE enabled = true")
    await asyncio.gather(*[evaluate_workflow(w) for w in workflows])


async def evaluate_workflow(workflow: dict):
    definition = workflow["definition"]
    nodes = {n["id"]: n for n in definition["nodes"]}
    edges = definition["edges"]

    def get_next(node_id: str, branch: str = None):
        return [
            e["target"] for e in edges
            if e["source"] == node_id
            and (branch is None or e.get("condition") == branch or e.get("condition") is None)
        ]

    async def run_from(node_id: str):
        node = nodes[node_id]

        if node["type"] == "trigger":
            for nid in get_next(node_id):
                await run_from(nid)

        elif node["type"] == "condition":
            result, values = await evaluate_condition(node["data"], workflow["user_id"])
            branch = "true" if result else "false"
            for nid in get_next(node_id, branch):
                await run_from(nid)

        elif node["type"] == "action":
            await execute_action(node, workflow, values if "values" in dir() else {})

        elif node["type"] == "delay":
            await asyncio.sleep(node["data"]["hours"] * 3600)
            for nid in get_next(node_id):
                await run_from(nid)

    trigger_nodes = [n["id"] for n in definition["nodes"] if n["type"] == "trigger"]
    for tid in trigger_nodes:
        await run_from(tid)


async def evaluate_condition(condition: dict, user_id: str) -> tuple[bool, dict]:
    metric = condition["metric"]
    field_id = condition["field_id"]
    threshold = condition["threshold"]
    op = condition["operator"]

    value = await fetch_metric(metric, field_id, user_id)
    triggered = {
        "<":  value < threshold,
        ">":  value > threshold,
        "<=": value <= threshold,
        ">=": value >= threshold,
        "==": value == threshold,
    }[op]

    return triggered, {
        "metric": metric, "value": value,
        "threshold": threshold, "field_id": field_id,
        "field_name": await get_field_name(field_id)
    }


async def fetch_metric(metric: str, field_id: str, user_id: str) -> float:
    if metric == "ndvi":
        result = await satellite_api.get_ndvi(field_id)
        return result["ndvi"]
    elif metric == "soil_moisture":
        result = await sensor_api.get_moisture(field_id)
        return result["value"]
    elif metric == "temperature":
        result = await weather_api.get_current(field_id)
        return result["temp_celsius"]


async def execute_action(node: dict, workflow: dict, values: dict):
    action = node["data"]

    # Cooldown check — prevents spam
    if not await check_cooldown(workflow["id"], node["id"], action.get("cooldown_hours", 4)):
        return

    # Generate message
    if action.get("use_ai_message"):
        message = await generate_ai_alert(action, values, workflow)
    else:
        message = action["message_template"].format(**values)

    # Send
    if action["channel"] == "whatsapp":
        await send_whatsapp(action["to"], message)
    elif action["channel"] == "telegram":
        await send_telegram(action["to"], message)

    # Log
    db.execute(
        "INSERT INTO alert_events (workflow_id, node_id, field_id, metric, value, threshold, fired_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (workflow["id"], node["id"], values.get("field_id"),
         values.get("metric"), values.get("value"), values.get("threshold"),
         datetime.now().isoformat())
    )


async def check_cooldown(workflow_id: str, node_id: str, hours: int) -> bool:
    row = db.fetch_one(
        "SELECT next_allowed FROM alert_cooldowns WHERE workflow_id=? AND node_id=?",
        (workflow_id, node_id)
    )
    if row and datetime.now() < datetime.fromisoformat(row["next_allowed"]):
        return False
    next_allowed = (datetime.now() + timedelta(hours=hours)).isoformat()
    db.execute("""
        INSERT INTO alert_cooldowns (workflow_id, node_id, next_allowed)
        VALUES (?, ?, ?)
        ON CONFLICT(workflow_id, node_id) DO UPDATE SET next_allowed=?
    """, (workflow_id, node_id, next_allowed, next_allowed))
    return True


async def generate_ai_alert(action: dict, values: dict, workflow: dict) -> str:
    from langchain_core.messages import HumanMessage
    result = await agri_app.ainvoke({
        "messages": [HumanMessage(
            f"Write a concise WhatsApp alert for a farmer.\n"
            f"Metric: {values['metric']} = {values['value']} "
            f"(threshold: {values['threshold']})\n"
            f"Field: {values.get('field_name', values['field_id'])}\n"
            f"Include: what it means, urgency level, one immediate action.\n"
            f"Keep under 200 characters."
        )],
        "user_id": workflow["user_id"]
    }, config={"configurable": {"thread_id": f"alert-{workflow['id']}"}})
    return result["messages"][-1].content
```

### WhatsApp Delivery

```python
# src/channels/whatsapp.py
import httpx, os

PHONE_NUMBER_ID = os.getenv("WA_PHONE_NUMBER_ID")
WA_TOKEN = os.getenv("WA_TOKEN")

async def send_whatsapp(to: str, message: str):
    """Send WhatsApp message via Meta Cloud API."""
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"https://graph.facebook.com/v19.0/{PHONE_NUMBER_ID}/messages",
            headers={"Authorization": f"Bearer {WA_TOKEN}"},
            json={
                "messaging_product": "whatsapp",
                "to": to,        # format: "213XXXXXXXXX" (no +)
                "type": "text",
                "text": {"body": message}
            }
        )
        resp.raise_for_status()
        return resp.json()
```

### Database Schema

```sql
-- Workflow definitions
CREATE TABLE workflows (
  id          TEXT PRIMARY KEY,
  user_id     TEXT NOT NULL,
  name        TEXT NOT NULL,
  definition  JSONB NOT NULL,
  enabled     BOOLEAN DEFAULT true,
  created_at  TIMESTAMPTZ DEFAULT now(),
  updated_at  TIMESTAMPTZ DEFAULT now()
);

-- Alert fire log
CREATE TABLE alert_events (
  id           SERIAL PRIMARY KEY,
  workflow_id  TEXT REFERENCES workflows(id),
  node_id      TEXT NOT NULL,
  field_id     TEXT NOT NULL,
  metric       TEXT NOT NULL,
  value        FLOAT NOT NULL,
  threshold    FLOAT NOT NULL,
  fired_at     TIMESTAMPTZ DEFAULT now(),
  resolved_at  TIMESTAMPTZ
);

-- Spam prevention
CREATE TABLE alert_cooldowns (
  workflow_id  TEXT NOT NULL,
  node_id      TEXT NOT NULL,
  next_allowed TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (workflow_id, node_id)
);

-- User memory
CREATE TABLE memories (
  id          SERIAL PRIMARY KEY,
  user_id     TEXT NOT NULL,
  category    TEXT NOT NULL,
  key         TEXT NOT NULL,
  value       TEXT NOT NULL,
  created_at  TIMESTAMPTZ DEFAULT now(),
  updated_at  TIMESTAMPTZ DEFAULT now(),
  UNIQUE (user_id, key)
);

CREATE INDEX idx_memories_user ON memories(user_id);
CREATE INDEX idx_workflows_user ON workflows(user_id);
CREATE INDEX idx_alert_events_workflow ON alert_events(workflow_id);
```

---

## 6. DESIGN PATTERNS USED

These are the patterns from OpenClaw applied to your agriculture agent:

### Factory + Dependency Injection

```python
# All external deps injected, never hardcoded — easy to test and swap
def create_default_channels():
    return {
        "whatsapp": WhatsAppSender(token=os.getenv("WA_TOKEN")),
        "telegram": TelegramSender(token=os.getenv("TG_TOKEN")),
    }

async def run_agent(
    user_id: str,
    message: str,
    channels = None    # inject in tests, use default in production
):
    channels = channels or create_default_channels()
    ...
```

### Chain of Responsibility — Validation Pipeline

```python
# Stack validations before executing an alert action
validation_chain = [
    check_user_exists,
    check_workflow_enabled,
    check_cooldown,
    check_field_access,
]

async def execute_with_validation(action, workflow, values):
    for check in validation_chain:
        if not await check(action, workflow, values):
            return  # any check fails → stop chain
    await execute_action(action, workflow, values)
```

### Strategy — Alert Message Generation

```python
# Swap message strategy without changing the caller
class TemplateStrategy:
    def generate(self, action, values) -> str:
        return action["message_template"].format(**values)

class AIStrategy:
    async def generate(self, action, values, workflow) -> str:
        return await generate_ai_alert(action, values, workflow)

# Caller doesn't care which strategy
strategy = AIStrategy() if action["use_ai_message"] else TemplateStrategy()
message = await strategy.generate(action, values)
```

### Observer — Alert Events

```python
# Decouple alert firing from logging/notifications
alert_listeners = []

def on_alert_fired(listener):
    alert_listeners.append(listener)
    return lambda: alert_listeners.remove(listener)   # returns unsubscribe

def emit_alert(event: dict):
    for listener in alert_listeners:
        listener(event)

# Register listeners at startup
on_alert_fired(log_to_db)
on_alert_fired(send_to_dashboard_websocket)
on_alert_fired(update_cooldown)
```

### Registry — Active Workflow Tracking

```python
# Track which workflows are currently evaluating
class WorkflowRegistry:
    def __init__(self):
        self._running: dict[str, asyncio.Task] = {}

    def register(self, workflow_id: str, task: asyncio.Task):
        self._running[workflow_id] = task

    def cancel(self, workflow_id: str):
        if task := self._running.pop(workflow_id, None):
            task.cancel()

    def is_running(self, workflow_id: str) -> bool:
        return workflow_id in self._running

registry = WorkflowRegistry()
```

### Decorator — Tool Authorization

```python
# Wrap any tool to add per-user permission checks
def require_subscription(tier: str):
    def decorator(tool_func):
        async def wrapper(user_id: str, *args, **kwargs):
            user = await get_user(user_id)
            if user["subscription"] < tier:
                return f"This feature requires {tier} subscription."
            return await tool_func(user_id, *args, **kwargs)
        return wrapper
    return decorator

@tool
@require_subscription("pro")
async def get_satellite_ndvi(user_id: str, field_id: str) -> dict:
    ...
```

---

## 7. PRODUCTION INFRASTRUCTURE ON RAILWAY

### Project Structure on Railway

```
Railway Project: agri-agent
├── Service: api          (FastAPI — handles chat + workflow API)
├── Service: worker       (APScheduler — runs alert evaluation)
├── Plugin: PostgreSQL    (main database)
├── Plugin: Redis         (sessions + queue)
└── Service: frontend     (React — static or Next.js)
```

### Why Separate api and worker?

- **api** needs to respond fast (< 200ms for HTTP, streaming for chat)
- **worker** runs background jobs every 5 minutes
- If worker hangs on a slow satellite API call, it doesn't affect chat
- You can scale them independently (more api replicas if traffic spikes)

---

### File Structure

```
agri-agent/
├── api/
│   ├── main.py              ← FastAPI app
│   ├── routes/
│   │   ├── chat.py          ← POST /chat (streaming)
│   │   ├── workflows.py     ← CRUD /workflows
│   │   └── webhooks.py      ← WhatsApp webhook
│   └── Dockerfile
│
├── worker/
│   ├── main.py              ← APScheduler entry
│   ├── evaluator.py         ← workflow graph walker
│   └── Dockerfile
│
├── src/
│   ├── agent/
│   │   ├── graph.py
│   │   ├── state.py
│   │   ├── nodes.py
│   │   ├── tools.py           ← identify_plant_disease (Plant.id) lives here
│   │   └── memory.py
│   ├── channels/
│   │   ├── whatsapp.py        ← send + download_whatsapp_image
│   │   └── telegram.py
│   └── workflows/
│       └── evaluator.py
│
├── skills/
│   ├── crop_disease.md
│   ├── soil_analysis.md
│   ├── irrigation.md
│   └── market_prices.md
│
├── frontend/               ← React + React Flow
│   ├── src/
│   └── package.json
│
└── railway.toml
```

---

### Dockerfiles

```dockerfile
# api/Dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

```dockerfile
# worker/Dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "worker/main.py"]
```

---

### railway.toml

```toml
[build]
builder = "dockerfile"

[[services]]
name = "api"
source = "api"

[services.deploy]
startCommand = "uvicorn api.main:app --host 0.0.0.0 --port $PORT"
healthcheckPath = "/health"
healthcheckTimeout = 30

[[services]]
name = "worker"
source = "worker"

[services.deploy]
startCommand = "python worker/main.py"
```

---

### FastAPI Application

```python
# api/main.py
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from contextlib import asynccontextmanager
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
import os

app = FastAPI(title="Agri Agent API")

# Initialize checkpointer on startup
@asynccontextmanager
async def lifespan(app: FastAPI):
    db_url = os.getenv("DATABASE_URL")
    async with AsyncPostgresSaver.from_conn_string(db_url) as checkpointer:
        await checkpointer.setup()
        from src.agent.graph import build_graph
        app.state.agent = build_graph(checkpointer)
        yield

app = FastAPI(lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/chat")
async def chat(request: ChatRequest):
    """Streaming chat endpoint."""
    config = {"configurable": {"thread_id": request.session_id}}

    async def generate():
        async for event in app.state.agent.astream_events(
            {
                "messages": [HumanMessage(content=request.message)],
                "user_id": request.user_id,
                "query": request.message,
                "farmer_profile": None,
                "domain": "",
                "error": None,
                "retry_count": 0,
                "spawn_depth": 0,
            },
            config=config,
            version="v2"
        ):
            if event["event"] == "on_chat_model_stream":
                chunk = event["data"]["chunk"]
                if chunk.content:
                    yield f"data: {chunk.content}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.post("/workflows")
async def create_workflow(workflow: WorkflowDefinition):
    db.execute(
        "INSERT INTO workflows (id, user_id, name, definition, enabled) VALUES (?, ?, ?, ?, ?)",
        (workflow.id, workflow.user_id, workflow.name, workflow.definition.json(), True)
    )
    return {"status": "created"}


@app.post("/webhook/whatsapp")
async def whatsapp_webhook(request: Request):
    """Receive incoming WhatsApp messages — text and images."""
    body = await request.json()

    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            messages = change.get("value", {}).get("messages", [])
            for msg in messages:
                user_phone = msg["from"]

                if msg["type"] == "text":
                    text = msg["text"]["body"]
                    asyncio.create_task(
                        handle_whatsapp_message(user_phone, text, image_b64=None)
                    )

                elif msg["type"] == "image":
                    # Download image from WhatsApp and convert to base64
                    media_id = msg["image"]["id"]
                    caption = msg["image"].get("caption", "")
                    asyncio.create_task(
                        handle_whatsapp_image(user_phone, media_id, caption)
                    )

    return {"status": "ok"}


async def download_whatsapp_image(media_id: str) -> tuple[str, str]:
    """Download WhatsApp media and return (base64_string, mime_type)."""
    import base64
    WA_TOKEN = os.getenv("WA_TOKEN")

    async with httpx.AsyncClient() as client:
        # Step 1: get download URL
        meta = await client.get(
            f"https://graph.facebook.com/v19.0/{media_id}",
            headers={"Authorization": f"Bearer {WA_TOKEN}"}
        )
        meta.raise_for_status()
        download_url = meta.json()["url"]
        mime_type = meta.json().get("mime_type", "image/jpeg")

        # Step 2: download bytes
        img_resp = await client.get(
            download_url,
            headers={"Authorization": f"Bearer {WA_TOKEN}"}
        )
        img_resp.raise_for_status()

    image_b64 = base64.b64encode(img_resp.content).decode()
    return image_b64, mime_type


async def handle_whatsapp_image(user_phone: str, media_id: str, caption: str):
    """
    Handle an image message: download it, pass base64 to agent.
    The agent will call identify_plant_disease(image_base64) via its tool.
    """
    image_b64, _ = await download_whatsapp_image(media_id)

    # Inject image_base64 into a tool message the agent can use directly
    # The agent's system prompt tells it to call identify_plant_disease()
    # when it sees an image_base64 in the context
    text = caption or "Analyze this plant photo for any disease or problem."

    from langchain_core.messages import HumanMessage
    messages = [
        HumanMessage(content=[
            {"type": "text", "text": text},
            # Pass base64 as text so the agent can forward it to Plant.id tool
            {"type": "text", "text": f"[IMAGE_BASE64_FOR_PLANT_ID]: {image_b64}"}
        ])
    ]

    config = {"configurable": {"thread_id": f"wa-{user_phone}"}}
    result = await app.state.agent.ainvoke(
        {
            "messages": messages,
            "user_id": user_phone,
            "query": text,
            "farmer_profile": None,
            "domain": "crop_disease",  # pre-route to crop_disease when image received
            "error": None,
            "retry_count": 0,
            "spawn_depth": 0,
        },
        config=config
    )
    reply = result["messages"][-1].content
    await send_whatsapp(user_phone, reply)
```

---

### Worker (Alert Engine)

```python
# worker/main.py
import asyncio
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
import os

async def main():
    from src.workflows.evaluator import evaluate_all_workflows

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        evaluate_all_workflows,
        IntervalTrigger(minutes=5),
        id="workflow_evaluator",
        replace_existing=True,
        max_instances=1       # never run two evaluations at once
    )

    scheduler.start()
    print("Worker started — evaluating workflows every 5 minutes")

    try:
        await asyncio.Event().wait()  # run forever
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown()

if __name__ == "__main__":
    asyncio.run(main())
```

---

### Environment Variables on Railway

Set these in Railway's Variables tab for each service:

```bash
# Required for both api and worker
DATABASE_URL=postgresql://...         # auto-set by Railway PostgreSQL plugin
REDIS_URL=redis://...                 # auto-set by Railway Redis plugin
ANTHROPIC_API_KEY=sk-ant-...

# WhatsApp (Meta Cloud API)
WA_TOKEN=...
WA_PHONE_NUMBER_ID=...
WA_VERIFY_TOKEN=...                   # for webhook verification

# Plant.id — specialist plant disease vision model (web.plant.id)
PLANT_ID_API_KEY=...

# Optional external APIs
OPENWEATHER_API_KEY=...
SENTINEL_HUB_CLIENT_ID=...
SENTINEL_HUB_CLIENT_SECRET=...

# Agent config
MAX_RETRY_COUNT=3
ALERT_DEFAULT_COOLDOWN_HOURS=4
```

---

### requirements.txt

```
fastapi>=0.115
uvicorn[standard]>=0.30
langgraph>=0.2
langchain-anthropic>=0.3
langchain-core>=0.3
langgraph-checkpoint-postgres>=2.0
httpx>=0.27             # used for Plant.id + WhatsApp image download
apscheduler>=3.10
psycopg[binary,pool]>=3.1
redis>=5.0
pydantic>=2.0
python-dotenv>=1.0
```

---

### Production Checklist

```
Infrastructure
  ✅ api and worker as separate Railway services
  ✅ PostgreSQL plugin (not SQLite in production)
  ✅ Redis plugin (for session caching + rate limiting)
  ✅ Health check endpoint /health on api service
  ✅ All secrets in Railway Variables (never in code)

Agent
  ✅ AsyncPostgresSaver (not MemorySaver) for checkpointing
  ✅ Retry logic (max 3 retries)
  ✅ Streaming responses (StreamingResponse)
  ✅ Farmer profile loaded at session start
  ✅ Skills directory deployed with the app

Vision (Plant.id)
  ✅ PLANT_ID_API_KEY set in Railway Variables
  ✅ Image download from WhatsApp via Meta API before calling Plant.id
  ✅ identify_plant_disease() always called when image received (enforced in crop_disease skill)
  ✅ Diagnosis saved to diagnosis_history via save_memory() after each analysis
  ✅ Confidence threshold — agent warns user when < 40% and asks for clearer photo

Alerts
  ✅ Worker runs in separate service
  ✅ max_instances=1 on scheduler (no duplicate runs)
  ✅ Cooldown table prevents alert spam
  ✅ All alert events logged to alert_events table
  ✅ WhatsApp webhook verified (WA_VERIFY_TOKEN)

Security
  ✅ WhatsApp webhook signature validation
  ✅ User ID always passed explicitly (never inferred)
  ✅ Owner-only tools protected (Decorator pattern)
  ✅ Input validation via Pydantic models

Observability
  ✅ Structured logging (JSON format)
  ✅ Alert event table = audit trail
  ✅ Health check for Railway auto-restart
```

---

## ARCHITECTURE FINAL SUMMARY

```
FARMER
  │  WhatsApp / Web
  ▼
Railway: api service (FastAPI)
  │  POST /chat          → LangGraph agent (streaming)
  │  POST /workflows     → save React Flow graph to PostgreSQL
  │  POST /webhook/wa    → receive WhatsApp messages → agent
  │
  ├── LangGraph StateGraph
  │     load_context → router → agent ⟷ tools → END
  │     checkpointer: AsyncPostgresSaver (Railway PostgreSQL)
  │
  └── Tools: identify_plant_disease (Plant.id API),
             get_soil_analysis, get_weather_forecast,
             get_ndvi, get_commodity_prices,
             recommend_fertilizer, save_memory, load_skill

Railway: worker service (APScheduler)
  │  every 5 min
  │    load enabled workflows from PostgreSQL
  │    walk graph: trigger → condition → action
  │    fetch metrics (NDVI, soil moisture, weather)
  │    check cooldown table
  │    send WhatsApp alert
  └── log to alert_events

Railway: PostgreSQL plugin
  │  workflows, memories, alert_events, alert_cooldowns, users

Railway: Redis plugin
  └  rate limiting, session cache

Railway: frontend service (React + React Flow)
  └  workflow builder UI → saves to api /workflows
```

---

*Guide built from reverse-engineering OpenClaw's agent system (15 design patterns identified) + LangGraph best practices. Updated: 2026-03-17.*

---

## APPENDIX — Plant.id Integration Reference

### How the image flow works end-to-end

```
Farmer sends leaf photo on WhatsApp
        │
        ▼
Meta Cloud API webhook → POST /webhook/whatsapp
        │  msg.type == "image"
        │  msg.image.id = "media_id_xyz"
        ▼
download_whatsapp_image(media_id)
        │  GET graph.facebook.com/v19.0/{media_id}  → download URL
        │  GET {download_url} with Bearer token      → raw bytes
        │  base64.b64encode(bytes)                   → image_b64
        ▼
LangGraph agent invoked with:
  domain = "crop_disease"   (pre-routed)
  messages = [HumanMessage with image_b64 in context]
        │
        ▼
Agent reads crop_disease skill → follows instructions
        │
        ▼
Agent calls identify_plant_disease(image_base64=image_b64)
        │
        ▼
Plant.id API  POST /api/v3/health_assessment
        │  returns: disease, confidence, treatment
        ▼
Agent formats response (disease name in Arabic, severity, treatment)
        │
        ▼
save_memory(user_id, "diagnosis_history", "wheat_2026-03-17", result)
        │
        ▼
send_whatsapp(user_phone, formatted_reply)
```

### Plant.id Response Fields Used

| Field | Used for |
|-------|---------|
| `health_assessment.is_healthy.binary` | Skip treatment if healthy |
| `diseases[0].name` | Disease name shown to farmer |
| `diseases[0].probability` | Confidence % + severity label |
| `diseases[0].description` | Explanation for the agent to paraphrase |
| `diseases[0].treatment.chemical` | Fungicide/pesticide recommendations |
| `diseases[0].treatment.biological` | Organic alternatives |
| `diseases[0].treatment.prevention` | Next season advice |
| `diseases[1..2]` | Shown as "other possibilities" when confidence < 60% |

### Cost Estimate

| Plan | Calls/month | Price | Fits |
|------|------------|-------|------|
| Free | 100 | $0 | Development |
| Basic | 500 | ~$20 | Early users (< 50 farmers) |
| Pro | 5000 | ~$100 | Growth stage |

Each WhatsApp image = 1 Plant.id API call.
