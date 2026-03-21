# AI Agents V2 — Technical Reference
> Last updated: 2026-03-19
> Location: `app/AI_AGENTS_V2/`
> Status: Production-ready (all critical/high issues resolved)

---

## TABLE OF CONTENTS

1. [Architecture Overview](#1-architecture-overview)
2. [File Structure](#2-file-structure)
3. [Core Components](#3-core-components)
4. [Data Flow (Request Lifecycle)](#4-data-flow-request-lifecycle)
5. [Tool System](#5-tool-system)
6. [Skills System](#6-skills-system)
7. [Conversation Persistence](#7-conversation-persistence)
8. [Configuration Reference](#8-configuration-reference)
9. [API Endpoints](#9-api-endpoints)
10. [Key Design Decisions](#10-key-design-decisions)
11. [Production Fixes Applied](#11-production-fixes-applied)
12. [Database Migrations Required](#12-database-migrations-required)
13. [Environment Variables](#13-environment-variables)
14. [What NOT to Change Without Reading This First](#14-what-not-to-change-without-reading-this-first)

---

## 1. ARCHITECTURE OVERVIEW

```
Client (Web / WhatsApp / Telegram — future)
        │
        ▼
  FastAPI Endpoints (/v2/chat, /v2/diagnose, /v2/chat/ws)
        │
        ▼
  Orchestrator (app/AI_AGENTS_V2/agents/orchestrator.py)
  ├── Load farmer profile (farm data + indices metadata)
  ├── Load conversation history (Supabase checkpointer)
  ├── Classify intent (rules + Ollama qwen2.5:1.5b)
  └── Run ReAct Agent (Claude Sonnet)
           │
           ├── Think
           ├── Call Tools (Neo4j, OpenMeteo, Supabase, skills)
           ├── Observe results
           └── Repeat → Final response
        │
        ▼
  Save conversation → Supabase (agent_conversations table)
        │
        ▼
  ChatResponse (response + diagnoses + interventions + weather)
```

**V2 vs V1 key difference**: V1 used a rigid LangGraph pipeline with fixed node order.
V2 uses a free ReAct loop — the agent decides tool order and can call any tool multiple times.

---

## 2. FILE STRUCTURE

```
app/AI_AGENTS_V2/
├── __init__.py
├── config.py                    # Central config (extends app/config/config.py)
│
├── api/
│   ├── router.py                # FastAPI routes (/v2/*)
│   └── deps.py                  # JWT auth (reuses V1 pattern)
│
├── agents/
│   ├── orchestrator.py          # Main gateway — entry point for all requests
│   ├── base.py                  # ReAct loop engine
│   ├── intent.py                # Intent classifier (rules + Ollama)
│   └── tools.py                 # 13 tool definitions + handlers
│
├── core/
│   ├── llm.py                   # LLM wrapper (Anthropic + Ollama)
│   ├── weather.py               # OpenMeteo client (free API, no key)
│   ├── persistence.py           # Supabase conversation checkpointer
│   └── channel.py               # Channel abstraction (web/WhatsApp/Telegram)
│
├── graph_db/
│   └── client.py                # Neo4j client (async, with timeouts)
│
├── models/
│   ├── state.py                 # AgentState, Intent enum, diagnosis types
│   └── messages.py              # ChatRequest, ChatResponse, DiagnoseRequest
│
├── services/
│   └── farm.py                  # Farm data loader (imports V1 farm_service)
│
├── skills/
│   ├── loader.py                # Skill loading + user skill sanitization
│   └── base_skills/
│       ├── crop_diagnosis.md
│       ├── intervention_planning.md
│       ├── weather_interpretation.md
│       └── general_agronomy.md
│
└── ARCHITECTURE.md
```

---

## 3. CORE COMPONENTS

### 3.1 Orchestrator (`agents/orchestrator.py`)

Entry point for all requests. Singleton: `orchestrator = Orchestrator()`.

**`process(request: ChatRequest) -> ChatResponse`** flow:
1. Load farmer profile via `load_farmer_profile(farm_id)` → injected into system prompt
2. Load thread from checkpointer + extract `thread_version` for optimistic locking
3. Classify intent (DIAGNOSTIC | CHAT | GREETING)
4. GREETING → return hardcoded response (ar/fr/en)
5. Other → run ReAct agent with skill injection
6. Save thread with `expected_version` (prevents concurrent overwrites)

**System prompt structure**:
```
ORCHESTRATOR_SYSTEM_PROMPT (base instructions + available skills list)
+ FARMER_PROFILE_SECTION (farm name, crop, region, lat/lon, growth stage, indices)
  OR NO_PROFILE_SECTION (if no farm_id)
+ Loaded Skills (crop_diagnosis + intervention_planning + weather for DIAGNOSTIC,
                 general_agronomy for CHAT)
+ User custom_skill (if provided, sanitized)
```

### 3.2 ReAct Agent (`agents/base.py`)

Class: `ReActAgent`. The loop:
```python
while iteration < max_iterations (15):
    response = await llm.ainvoke(messages, tools=TOOL_DEFINITIONS)
    if no tool_calls → return final response
    for each tool_call:
        if tool in failed_tools → skip with message to agent
        result = await handle_tool_call(name, args)
        if error in result → increment failure_count[tool]
        if failure_count[tool] >= 2 → add to failed_tools (blocked)
    append tool results → continue loop
```

**Tool failure tracking**: prevents agent from calling the same broken tool 15 times.

### 3.3 Intent Router (`agents/intent.py`)

Hybrid: rules first (fast), Ollama fallback (accurate).
- Rule-based: keyword lists for GREETING and DIAGNOSTIC (0.85+ confidence → skip LLM)
- LLM: sends to `qwen2.5:1.5b` on Railway Ollama
- User input wrapped in `<user_message>` tags to prevent prompt injection
- Regex parses `INTENT|CONFIDENCE` from LLM response (robust, not `split()`)

### 3.4 LLM Wrapper (`core/llm.py`)

`LLMWrapper` supports two providers:
- `anthropic`: Claude Sonnet (main reasoning), full tool_use support
- `ollama`: LangChain ChatOllama (intent routing only, no tools)

**Factory functions**:
- `get_analysis_llm()` → Claude Sonnet 4 (`claude-sonnet-4-20250514`)
- `get_routing_llm()` → Ollama qwen2.5:1.5b OR Claude Haiku 4.5 (configurable fallback)

### 3.5 Neo4j Client (`graph_db/client.py`)

Singleton: `neo4j_client = Neo4jClient()`.

**Connection config**: pool size 25, connection lifetime 300s, acquisition timeout 10s.
**Query timeout**: 15s via `asyncio.wait_for`.
**All queries use exact match** `=` (not `CONTAINS`) for correctness and index performance.
**`get_all_stress_conditions()`** capped at `LIMIT 100`.

Key methods:
- `get_threshold_profile(crop_id, growth_stage_id, region_id)` — with region fallback
- `get_all_stress_conditions()` — for diagnosis matching
- `get_interventions(stress_condition_id, region_id)` — region-specific protocols
- `get_differential_diagnosis(condition_id)` — confused conditions
- `get_stress_progression(condition_id)` — what happens untreated
- `check_intervention_conflicts(intervention_ids)` — conflict detection
- `search_knowledge(query_text)` — fulltext search (falls back gracefully if index missing)

### 3.6 Weather Client (`core/weather.py`)

**OpenMeteo** — free API, no key required.
URL: `https://api.open-meteo.com/v1/forecast`

Returns per-day: temp max/min, precipitation, wind, humidity, ET₀, UV, soil temp/moisture.

**Mock fallback**: if API unreachable, returns deterministic estimated data.
The mock sets `_mock: True` in the response. Tools check this and add a
`"warning"` field so the agent knows the data is estimated.

`analyze_conditions(forecast)` → per-day agricultural flags:
- `spraying_suitable`, `irrigation_needed`, `field_work_suitable`
- `fertilization_optimal`, `harvest_suitable`, `frost_risk`
- `heat_stress_risk`, `fungal_disease_risk`, `water_balance_mm`

### 3.7 Persistence (`core/persistence.py`)

Supabase table: `agent_conversations`.

**Optimistic locking**: every thread has a `version` integer.
- `load_thread()` returns `version`
- `save_thread(..., expected_version=N)` does `UPDATE WHERE version = N`
- If no rows updated → conflict → `_merge_and_save()` reloads + appends delta

Singleton: `checkpointer = ConversationCheckpointer()`.

### 3.8 Farm Service (`services/farm.py`)

Imports `farm_service` from V1 (`app.AI_AGENTS.services.farm_services`).

**Farm = Field** in this system. No separate field concept. Only `farm_id`.

`load_farmer_profile(farm_id)` returns:
```python
{
  "farm_id", "farm_name", "crop_type", "region_id",
  "area_hectares", "latitude", "longitude",
  "growth_stage", "last_observation_date", "indices_available"
}
```

---

## 4. DATA FLOW (REQUEST LIFECYCLE)

```
POST /v2/chat
  body: { message, user_id, farm_id, thread_id?, custom_skill? }
        │
        ▼
  Orchestrator.process()
  │
  ├─ load_farmer_profile(farm_id)  ←── Supabase farm_boundaries + vegetation_indices
  ├─ checkpointer.load_thread(thread_id)  ←── Supabase agent_conversations
  ├─ intent_router.classify(message, context)  ←── Ollama Railway
  │
  └─ ReActAgent.run(messages, context)
       │
       ├─ ainvoke → Claude Sonnet  ←── Anthropic API
       │    tool_use blocks
       │
       ├─ handle_tool_call("get_farm_indices", {farm_id})  ←── Supabase
       ├─ handle_tool_call("get_threshold_profile", {...})  ←── Neo4j
       ├─ handle_tool_call("classify_indices", {...})  ←── pure logic
       ├─ handle_tool_call("find_matching_conditions", {...})  ←── Neo4j
       ├─ handle_tool_call("get_interventions", {...})  ←── Neo4j
       ├─ handle_tool_call("get_weather_forecast", {...})  ←── OpenMeteo
       └─ final ainvoke → response text
  │
  ├─ extract diagnoses/interventions/weather from tool_trace
  ├─ checkpointer.save_thread(..., expected_version=N)  ←── Supabase
  └─ return ChatResponse
```

---

## 5. TOOL SYSTEM

All 13 tools in `agents/tools.py`. Defined in Anthropic format (`input_schema`).

| Tool | Description | Backend |
|------|-------------|---------|
| `get_farm_data` | Farm info (crop, region, location) | Supabase |
| `get_farm_indices` | Current vegetation indices | Supabase |
| `get_threshold_profile` | Normal ranges for crop/stage/region | Neo4j |
| `classify_indices` | Status + trend for each index | Pure logic |
| `find_matching_conditions` | Diagnosis candidates with confidence | Neo4j |
| `get_interventions` | Treatments for a condition | Neo4j |
| `get_stress_progression` | What happens untreated | Neo4j |
| `get_differential_diagnosis` | Similar conditions, differentiators | Neo4j |
| `get_weather_forecast` | 1-16 day forecast | OpenMeteo |
| `analyze_weather_conditions` | Agricultural suitability flags | Pure logic |
| `load_skill` | Load domain knowledge into context | File system |
| `search_knowledge_graph` | Fulltext search over KG | Neo4j |
| `check_intervention_conflicts` | Conflicts between treatments | Neo4j |

**All handlers validate required args via `_require(args, *keys)`** before accessing them.
Missing args return `{"error": "Missing required arguments: ..."}` — never raises KeyError.

**`handle_tool_call(name, args)`** wraps all handlers in try/except.
Unknown tools return helpful error with available tool list.

---

## 6. SKILLS SYSTEM

Skills are markdown files injected into the system prompt at request time.

**Base skills** (`skills/base_skills/`):
- `crop_diagnosis.md` — index interpretation, severity levels, response style
- `intervention_planning.md` — urgency triage, conflict avoidance, weather windows
- `weather_interpretation.md` — ET₀, disease risk, frost/heat thresholds
- `general_agronomy.md` — North African context, common crops, local challenges

**Injection logic** (orchestrator):
- DIAGNOSTIC intent → `crop_diagnosis + intervention_planning + weather_interpretation`
- CHAT intent → `general_agronomy`

**User skills**: `ChatRequest.custom_skill` (string) is loaded via `skill_loader.load_user_skill()`.
The loader sanitizes against prompt injection (blocks role-overriding patterns).
Max length: `agent_config.max_skill_length` (5000 chars).

**Dynamic loading**: Agent can also call `load_skill` tool mid-conversation to load any skill.

---

## 7. CONVERSATION PERSISTENCE

Table: `agent_conversations` (Supabase)

Schema:
```sql
CREATE TABLE agent_conversations (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  thread_id TEXT NOT NULL UNIQUE,
  user_id TEXT NOT NULL,
  farm_id TEXT,
  messages JSONB DEFAULT '[]'::jsonb,
  metadata JSONB DEFAULT '{}'::jsonb,
  version INTEGER DEFAULT 1,
  created_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX idx_agent_conv_user ON agent_conversations(user_id);
CREATE INDEX idx_agent_conv_thread ON agent_conversations(thread_id);
```

**Messages format**: `[{"role": "user"|"assistant", "content": "..."}, ...]`

**Thread lifecycle**:
- New conversation → `thread_id = uuid4()` (generated if not provided by client)
- Resumed conversation → client passes `thread_id` from previous response
- WebSocket → `thread_id` is in the URL path `/v2/chat/ws/{thread_id}`

**History window**: last 10 messages sent to agent (prevents token overflow).

---

## 8. CONFIGURATION REFERENCE

File: `app/AI_AGENTS_V2/config.py`

| Setting | Default | Notes |
|---------|---------|-------|
| `analysis_model` | `claude-sonnet-4-20250514` | Main reasoning LLM |
| `routing_fallback_model` | `claude-haiku-4-5-20251001` | When Ollama disabled |
| `use_ollama_for_routing` | from app config | Toggle Ollama intent routing |
| `ollama_routing_model` | from app config | `qwen2.5:1.5b` on Railway |
| `max_agent_iterations` | 15 | ReAct loop cap |
| `max_subagent_depth` | 3 | Future subagent nesting limit |
| `max_retries` | 3 | Reserved for future retry logic |
| `max_skill_length` | 5000 | Max chars for user-injected skill |
| `allow_user_skills` | True | Enable `custom_skill` in requests |

`agent_config.validate()` is called at app startup. Raises `ValueError` if
`ANTHROPIC_API_KEY`, `NEO4J_URI`, or (when Ollama enabled) `OLLAMA_BASE_URL` are missing.

---

## 9. API ENDPOINTS

Base prefix: `/v2`

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `POST` | `/v2/chat` | JWT | Main chat endpoint, returns full ChatResponse |
| `WS` | `/v2/chat/ws/{thread_id}` | JWT (query param) | Streaming chat, sends chunks |
| `POST` | `/v2/diagnose` | JWT | Direct diagnostic (no chat context) |
| `GET` | `/v2/skills` | JWT | List available skills |
| `GET` | `/v2/health` | None | Health check — returns 503 if Neo4j down |

**WebSocket protocol**:
- Client sends: `{"message": "...", "farm_id": "...", "custom_skill": "..."}`
- Server sends: `{type: "start"}` → `{type: "intent"}` → `{type: "chunk", content: "..."}` × N → `{type: "complete", data: {...}}`
- On error: `{type: "error", message: "..."}`

**ChatRequest fields**:
```python
message: str
user_id: str          # overwritten with JWT user id server-side
farm_id: str | None
thread_id: str | None  # generated if not provided
metadata: dict         # internal use (ws passes conversation_history here)
custom_skill: str | None
```

**ChatResponse fields**:
```python
response: str
intent: str            # "diagnostic" | "chat" | "greeting"
thread_id: str         # always returned — client should store this
diagnoses: List[DiagnosisDetail]
interventions: List[InterventionDetail]
overall_severity: str | None  # "healthy"|"mild"|"moderate"|"severe"|"critical"
weather_summary: dict | None
metadata: dict         # iterations, tools_used, farmer_profile_loaded
```

---

## 10. KEY DESIGN DECISIONS

### Farm = Field
There is no separate Field concept. `farm_id` is the only identifier.
All references to `field_ids` were removed from V2. The V1 farm_service
returns farm objects — we treat the first field of each farm as the farm itself.

### No LangGraph
V2 does not use LangGraph. The ReAct loop is custom code in `base.py`.
This avoids LangGraph's rigidity and makes it easier to add custom logic
(tool failure tracking, skill injection, profile pre-loading, etc.).

### Farmer Profile Pre-loading
The farmer profile is loaded BEFORE the agent starts thinking.
It is injected into the system prompt, so the agent already knows:
farm name, crop, region, lat/lon, growth stage, available indices.
The agent does NOT need to call `get_farm_data` as its first tool.

### Intent: 3 Categories Only
DIAGNOSTIC | CHAT | GREETING. No TASK_PLANNING, ADVISORY, etc.
This keeps routing simple. The agent handles nuance via its system prompt.

### Channel Abstraction
`core/channel.py` defines `IncomingMessage`/`OutgoingMessage` channel-agnostic models.
Currently only `WebAdapter` is implemented. WhatsApp/Telegram adapters will
translate to/from these models without touching the orchestrator.

### Tool Failure Blocking
After 2 consecutive failures for the same tool, the ReAct loop blocks that tool
and tells the agent to use a different approach. Prevents wasting iterations
when Neo4j or another service is down.

### Optimistic Locking
The `version` column in `agent_conversations` prevents concurrent requests
from the same user overwriting each other's messages. This matters for
long-running diagnostic requests where multiple messages might arrive.

---

## 11. PRODUCTION FIXES APPLIED

All issues found in the production readiness audit have been fixed:

| Issue | Fix Location |
|-------|-------------|
| Race condition in checkpointer | `core/persistence.py` — version/CAS |
| Neo4j no timeout | `graph_db/client.py` — asyncio.wait_for 15s |
| Neo4j connection not closed | `main.py` — lifespan cleanup |
| Neo4j CONTAINS queries (wrong matches) | `graph_db/client.py` — exact match `=` |
| Neo4j unbounded results | `graph_db/client.py` — LIMIT 100 |
| Tool handlers KeyError on missing args | `agents/tools.py` — `_require()` validator |
| Intent classifier prompt injection | `agents/intent.py` — `<user_message>` tags |
| Intent classifier float parse error | `agents/intent.py` — regex parser |
| WebSocket not closed on error | `api/router.py` — finally close |
| ReAct retries broken tools | `agents/base.py` — failure counter + blocked set |
| Mock weather returned silently | `agents/tools.py` — warning field added |
| Silent JSON parse failures | `agents/orchestrator.py` — logger.warning |
| No startup config validation | `config.py` — validate() method |
| Hardcoded Haiku model | `config.py` — `routing_fallback_model` setting |
| Health check always "ok" | `api/router.py` — 503 when degraded |
| Orchestrator ignores version | `agents/orchestrator.py` — expected_version |

---

## 12. DATABASE MIGRATIONS REQUIRED

### Supabase — agent_conversations table

```sql
CREATE TABLE IF NOT EXISTS agent_conversations (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  thread_id TEXT NOT NULL UNIQUE,
  user_id TEXT NOT NULL,
  farm_id TEXT,
  messages JSONB DEFAULT '[]'::jsonb,
  metadata JSONB DEFAULT '{}'::jsonb,
  version INTEGER DEFAULT 1,
  created_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_agent_conv_user ON agent_conversations(user_id);
CREATE INDEX IF NOT EXISTS idx_agent_conv_thread ON agent_conversations(thread_id);
```

### Neo4j — Expected node types and relationships

```
(:ThresholdProfile { crop_id, growth_stage_id, region_id, thresholds, expected_trajectory })
(:StressCondition { id, name, category, description, severity_level, yield_impact_percent })
(:IndexSignature { id, index_conditions, min_conditions_for_match, confidence_threshold })
(:InterventionProtocol { id, name, type, rate, timing, application_method, applicable_regions })
(:Crop { id, name })
(:GrowthStage { id, name, order })

StressCondition -[:INDICATED_BY]-> IndexSignature
StressCondition -[:TREATED_BY { priority }]-> InterventionProtocol
StressCondition -[:PROGRESSES_TO { typical_days, intervention_window_days }]-> StressCondition
StressCondition -[:CONFUSED_WITH { confusion_frequency, key_differentiators }]-> StressCondition
StressCondition -[:CO_OCCURS_WITH { frequency, mechanism }]-> StressCondition
Intervention -[:CONFLICTS_WITH { severity, reason, minimum_gap_hours }]-> Intervention
Intervention -[:SYNERGIZES_WITH { synergy_type, benefit, combined_effectiveness }]-> Intervention
Crop -[:HAS_STAGE]-> GrowthStage
```

Optional (for `search_knowledge` tool):
```cypher
CALL db.index.fulltext.create('agricultural_knowledge',
  ['StressCondition', 'InterventionProtocol', 'Crop'],
  ['name', 'description']
)
```

---

## 13. ENVIRONMENT VARIABLES

Variables consumed by V2 (from `app/config/config.py` → `agent_config`):

| Variable | Required | Description |
|----------|----------|-------------|
| `ANTHROPIC_API_KEY` | YES | Claude API key |
| `NEO4J_URI` | YES | bolt://... or neo4j+s://... |
| `NEO4J_USER` | YES | Neo4j username |
| `NEO4J_PASSWORD` | YES | Neo4j password |
| `OLLAMA_BASE_URL` | If Ollama routing | Railway Ollama URL |
| `OLLAMA_ROUTING_MODEL` | If Ollama routing | `qwen2.5:1.5b` |
| `USE_OLLAMA_FOR_ROUTING` | No | bool, default True |
| Supabase config | YES | Shared with V1 |

---

## 14. WHAT NOT TO CHANGE WITHOUT READING THIS FIRST

1. **`farm_id` is the only identifier** — never add `field_id` or `field_ids` back.
   V1 has fields, V2 does not. V2 treats farm_service's `get_farm_fields()[0]` as the farm.

2. **The `version` column** — critical for concurrency. Do not remove from Supabase schema.
   If you change persistence logic, test concurrent requests to the same `thread_id`.

3. **Tool `input_schema`** — these are sent to Anthropic. Changing required fields
   changes what the agent passes to handlers. Always update both schema AND handler together.

4. **System prompt structure** — the order matters. Profile section must come after
   the main instructions and before skills, or the agent ignores profile data.

5. **`_require()` in tool handlers** — all handlers use this for validation.
   If you add a new tool, add `_require()` at the top of the handler.

6. **`get_routing_llm()` vs `get_analysis_llm()`** — routing LLM has NO tools.
   Never pass tools to the routing LLM (Ollama doesn't support them).

7. **`neo4j_client.close()`** is called in `main.py` lifespan cleanup.
   If you add another Neo4j client, add its close() there too.

8. **Skills are markdown** — base skills live in `skills/base_skills/*.md`.
   Skill names must match file names (without `.md`). Adding a new skill:
   - Create the `.md` file
   - Add its name/description to `skill_loader.list_skills()` if hardcoded
   - Add it to the `enum` in the `load_skill` tool definition

---

*This document covers everything needed to understand, modify, and extend V2.
For the V1 system, see `app/AI_AGENTS/` and `.claude/AGRI_AGENT_COMPLETE_GUIDE.md`.*
