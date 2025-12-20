# AI_AGENTS Architecture Documentation

## Overview

The `AI_AGENTS` module is a **multi-agent agricultural AI system** built using [LangGraph](https://github.com/langchain-ai/langgraph) for orchestrating complex workflows. It provides intelligent field diagnostics, task planning, and advisory services for precision agriculture.

The system uses:
- **Anthropic Claude** as the LLM backbone (Haiku for routing, Sonnet for analysis)
- **Neo4j** as a knowledge graph for agricultural ontology
- **LangGraph** for agent workflow orchestration
- **FastAPI** for REST/WebSocket API endpoints

---

## High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              API LAYER                                      │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐ │
│  │  /chat      │  │  /farms     │  │  /tasks     │  │  /dashboard         │ │
│  │  (REST+WS)  │  │  (REST)     │  │  (REST)     │  │  (REST)             │ │
│  └──────┬──────┘  └─────────────┘  └─────────────┘  └─────────────────────┘ │
└─────────┼───────────────────────────────────────────────────────────────────┘
          │
          ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                         ORCHESTRATOR AGENT                                  │
│  ┌───────────────────────────────────────────────────────────────────────┐  │
│  │  Entry Point for All User Interactions                                │  │
│  │                                                                       │  │
│  │  1. classify_intent ──► Determine what user wants                     │  │
│  │  2. Route to specialist agent based on intent                         │  │
│  │  3. Generate final response                                           │  │
│  └───────────────────────────────────────────────────────────────────────┘  │
└─────────┬─────────────────────┬─────────────────────┬───────────────────────┘
          │                     │                     │
          ▼                     ▼                     ▼
┌─────────────────┐   ┌─────────────────┐   ┌─────────────────┐
│   DIAGNOSTIC    │   │  TASK PLANNER   │   │    ADVISORY     │
│     AGENT       │   │     AGENT       │   │     AGENT       │
├─────────────────┤   ├─────────────────┤   ├─────────────────┤
│ Field health    │   │ Generate farm   │   │ RAG-based Q&A   │
│ analysis using  │   │ tasks based on  │   │ using knowledge │
│ vegetation      │   │ diagnoses &     │   │ graph + vector  │
│ indices         │   │ weather         │   │ store           │
└────────┬────────┘   └────────┬────────┘   └────────┬────────┘
         │                     │                     │
         └─────────────────────┴─────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           CORE SERVICES                                     │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐ │
│  │  LLM        │  │  Neo4j      │  │  Weather    │  │  Vector Store       │ │
│  │  Wrapper    │  │  Client     │  │  Client     │  │  (Embeddings)       │ │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────────────┘ │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Directory Structure

```
app/AI_AGENTS/
├── agents/                    # LangGraph agent definitions
│   ├── orchestrator/          # Main routing agent (entry point)
│   │   ├── graph.py          # LangGraph workflow definition
│   │   ├── state.py          # State schema (OrchestratorState)
│   │   ├── nodes.py          # Node functions (classify, route, respond)
│   │   └── router.py         # Intent classification logic
│   ├── diagnostic/           # Field health analysis agent
│   │   ├── graph.py          # Diagnostic workflow
│   │   ├── state.py          # DiagnosticState schema
│   │   └── nodes.py          # Threshold loading, scoring, diagnosis
│   ├── task_planner/         # Task generation agent
│   │   ├── graph.py          # Task planning workflow
│   │   ├── state.py          # TaskPlannerState schema
│   │   └── nodes.py          # Task creation, scheduling, resources
│   └── advisory/             # RAG-based Q&A agent
│       ├── graph.py          # Advisory workflow
│       ├── state.py          # AdvisoryState schema
│       └── nodes.py          # Graph + vector retrieval, response gen
├── core/                     # Shared utilities
│   ├── llm.py               # Claude API wrapper (LLMWrapper)
│   ├── weather.py           # Weather API client
│   ├── embeddings.py        # Voyage AI embeddings (stub)
│   └── vector_store.py      # Qdrant vector store (stub)
├── graph_db/                 # Neo4j knowledge graph
│   ├── client.py            # Neo4jClient with domain queries
│   └── __init__.py
├── services/                 # Business logic services
│   ├── farm_services.py     # Farm, Field, Task services (stubs)
│   └── __init__.py
├── api/                      # FastAPI routes
│   ├── dependency.py        # Auth dependencies (JWT)
│   └── router/
│       ├── chat.py          # Chat endpoints (REST + WebSocket)
│       ├── dashboard.py     # Dashboard endpoints (stub)
│       ├── farms.py         # Farm management (stub)
│       └── tasks.py         # Task management (stub)
├── models/                   # Pydantic models
│   └── user.py              # User model
└── scripts/
    └── build_knowledge_graph.py  # Neo4j seeding script
```

---

## Agent Details

### 1. Orchestrator Agent (`agents/orchestrator/`)

**Purpose:** Central router that classifies user intent and delegates to specialist agents.

**Workflow:**
```
START
  │
  ▼
classify_intent ─────────────────────────────────────────────┐
  │                                                          │
  ├─── TASK_CONFIRMATION ──► handle_confirmation ──► END     │
  │                                                          │
  ├─── ADVISORY ──► run_advisory_agent ──► END               │
  │                                                          │
  └─── DIAGNOSTIC/TASK_PLANNING/FIELD_STATUS                 │
       │                                                     │
       ▼                                                     │
     load_context (weather, farm data)                       │
       │                                                     │
       ▼                                                     │
     run_diagnostic_agent                                    │
       │                                                     │
       ├─── TASK_PLANNING ──► run_task_planner ──┐           │
       │                                         │           │
       └─── OTHER ─────────────────────────────►─┼───────────┘
                                                 │
                                                 ▼
                                          generate_response
                                                 │
                                                 ▼
                                                END
```

**Intent Types:**
| Intent | Description | Routes To |
|--------|-------------|-----------|
| `DIAGNOSTIC` | Analyze field health | Diagnostic Agent |
| `TASK_PLANNING` | Generate work plan | Diagnostic → Task Planner |
| `ADVISORY` | General questions | Advisory Agent (RAG) |
| `TASK_CONFIRMATION` | Confirm/modify tasks | Confirmation Handler |
| `FIELD_STATUS` | Quick status check | Diagnostic Agent |

**Key Files:**
- `state.py`: Defines `OrchestratorState` with intent, tasks, diagnoses, weather
- `router.py`: `IntentRouter` class with LLM + rule-based classification
- `nodes.py`: All node functions including sub-agent invocation
- `graph.py`: `create_orchestrator_graph()` builds the LangGraph

---

### 2. Diagnostic Agent (`agents/diagnostic/`)

**Purpose:** Analyze vegetation indices to diagnose crop stress conditions.

**Workflow:**
```
START
  │
  ▼
load_threshold_profiles ──► Get crop/stage/region thresholds from Neo4j
  │
  ▼
classify_indices ──► Compare values to thresholds, determine trends
  │
  ▼
get_candidate_conditions ──► Query knowledge graph for matching stresses
  │
  ▼
score_candidates ──► Multi-index signature matching with confidence
  │
  ▼
resolve_diagnoses ──► Deduplicate, limit to top 3, determine severity
  │
  ▼
get_interventions ──► Get treatment recommendations from graph
  │
  ▼
generate_summary ──► LLM generates farmer-friendly summary
  │
  ▼
END
```

**Supported Vegetation Indices:**
- NDVI, EVI, SAVI, MSAVI, GNDVI, NDRE
- NDWI, CIG, CIRE, ARVI, NDMI, LAI

**Index Classification:**
- Status: `normal`, `low`, `stress_low`, `critical_low`, `high`, `stress_high`, `critical_high`
- Trend: `stable`, `declining`, `declining_rapid`, `rising`, `rising_rapid`

---

### 3. Task Planner Agent (`agents/task_planner/`)

**Purpose:** Convert diagnoses into scheduled, actionable farm tasks.

**Workflow:**
```
START
  │
  ▼
analyze_diagnoses ──► Convert each diagnosis to intervention candidates
  │
  ▼
add_routine_tasks ──► Add scouting/monitoring tasks
  │
  ▼
schedule_tasks ──► Schedule based on weather & priority
  │
  ▼
generate_details ──► LLM creates step-by-step instructions
  │
  ▼
calculate_resources ──► Sum time and resource requirements
  │
  ▼
generate_summary ──► Create plan summary
  │
  ▼
END
```

**Task Categories:**
`IRRIGATION`, `FERTILIZATION`, `PEST_MANAGEMENT`, `DISEASE_MANAGEMENT`,
`SCOUTING`, `HARVEST`, `PLANTING`, `SOIL_MANAGEMENT`, `EQUIPMENT`, `MONITORING`

**Priority Levels:**
- `CRITICAL`: Schedule ASAP (within 1-2 days)
- `HIGH`: Should do within 1-2 days
- `MEDIUM`: Within planning window
- `LOW`: Optional / can defer

**Weather-Aware Scheduling:**
- Spraying: Requires low rain probability, low wind
- Irrigation: Less urgent if rain expected
- Fertilization: Best before light rain
- Harvest: Needs dry conditions

---

### 4. Advisory Agent (`agents/advisory/`)

**Purpose:** Answer farmer questions using hybrid RAG (graph + vector retrieval).

**Workflow:**
```
START
  │
  ▼
analyze_query ──► Determine if retrieval needed
  │
  ├─── needs_retrieval=False ──► simple_response ──► END
  │
  └─── needs_retrieval=True
       │
       ▼
     retrieve_from_graph ──► Query Neo4j for structured knowledge
       │
       ▼
     retrieve_from_vector ──► Search Qdrant for documents
       │
       ▼
     combine_context ──► Format retrieved knowledge
       │
       ▼
     generate_response ──► LLM generates answer with sources
       │
       ▼
      END
```

**Graph Retrieval Types:**
- Threshold information (crop × stage)
- Stress conditions matching query
- Intervention protocols
- Vegetation index definitions

---

## Core Services

### LLM Wrapper (`core/llm.py`)

Provides a simplified interface to Anthropic Claude:

```python
class LLMWrapper:
    def __init__(self, model, temperature, max_tokens)
    async def ainvoke(self, messages) -> LLMResponse
```

**Factory Functions:**
- `get_routing_llm()`: Returns Haiku (fast, cheap) for intent classification
- `get_analysis_llm()`: Returns Sonnet (powerful) for complex analysis

**Note:** The current implementation has a bug on line 41 - it calls `client.apredict()` but should be `client.messages.create()`.

---

### Neo4j Client (`graph_db/client.py`)

Rich domain-specific queries for the agricultural knowledge graph:

**Key Methods:**
| Method | Purpose |
|--------|---------|
| `get_contextual_thresholds()` | Index thresholds for crop × stage × region |
| `get_expected_trajectory()` | Expected index changes for growth stage |
| `get_conditions_for_pattern()` | Stress conditions from anomaly patterns |
| `get_index_responses()` | How indices respond to stress conditions |
| `match_anomaly_patterns()` | Find patterns matching observed behaviors |
| `get_differential_diagnosis()` | Conditions confused with current diagnosis |
| `get_co_occurring_conditions()` | Commonly co-occurring conditions |
| `get_stress_progression()` | What happens if untreated (timeline) |
| `get_interventions_for_condition()` | Treatment options with adjustments |
| `check_intervention_conflicts()` | Conflicts between planned interventions |
| `get_intervention_synergies()` | Interventions that work well together |

---

### Weather Client (`core/weather.py`)

Weather forecast integration for task scheduling:

```python
class WeatherClient:
    async def get_forecast(lat, lon, days) -> Dict
    def analyze_for_task_scheduling(forecast, days) -> Dict[str, Dict[str, bool]]
```

**Suitability Flags:**
- `spraying_suitable`: Rain < 30%, Wind < 15 km/h
- `irrigation_needed`: Expected precipitation < 5mm
- `fertilization_optimal`: Rain 20-60%, < 15mm
- `harvest_suitable`: Rain < 20%, < 2mm
- `field_work_suitable`: Rain < 50%, < 10mm

---

## Knowledge Graph Schema

### Node Types

| Label | Description | Key Properties |
|-------|-------------|----------------|
| `Crop` | Crop types (wheat, corn) | id, name, scientific_name |
| `Variety` | Crop varieties | id, name, typical_ndvi_max |
| `GrowthStage` | BBCH growth stages | id, name |
| `Region` | Geographic regions | id, name |
| `SoilType` | Soil classifications | id, name |
| `VegetationIndex` | Spectral indices | id, name, primary_sensitivity |
| `StressCondition` | Crop stress types | id, name, category, severity_level |
| `AnomalyPattern` | Multi-index patterns | id, name, differentiating_power |
| `Intervention` | Treatment protocols | id, name, type |
| `Product` | Products/inputs | id, name |
| `ThresholdProfile` | Contextual thresholds | crop_id, growth_stage_id, thresholds |

### Relationship Types

| Relationship | From → To | Purpose |
|--------------|-----------|---------|
| `TRANSITIONS_TO` | GrowthStage → GrowthStage | Stage progression |
| `RESPONDS_TO` | VegetationIndex → StressCondition | Index sensitivity |
| `SUGGESTS` | AnomalyPattern → StressCondition | Pattern → diagnosis |
| `TREATS` | Intervention → StressCondition | Treatment effectiveness |
| `PROGRESSES_TO` | StressCondition → StressCondition | Stress escalation |
| `CONFUSED_WITH` | StressCondition → StressCondition | Differential diagnosis |
| `CO_OCCURS_WITH` | StressCondition → StressCondition | Co-morbidity |
| `CONFLICTS_WITH` | Intervention → Intervention | Treatment conflicts |
| `SYNERGIZES_WITH` | Intervention → Intervention | Treatment synergies |
| `SENSITIVE_TO` | GrowthStage → StressCondition | Stage vulnerability |
| `HAS_EXPECTED_RANGE` | VegetationIndex → GrowthStage | Optimal thresholds |

---

## API Endpoints

### Chat API (`api/router/chat.py`)

**POST /chat/**
- Synchronous chat with full orchestrator workflow
- Request: `{ message, farm_id?, field_ids?, thread_id?, planning_horizon_days? }`
- Response: `{ response, intent, proposed_tasks?, diagnoses?, awaiting_confirmation, thread_id }`

**WebSocket /chat/ws/{thread_id}**
- Real-time streaming chat
- Protocol:
  1. Client sends auth: `{ token: "..." }`
  2. Server confirms: `{ status: "connected", thread_id: "..." }`
  3. Client sends message: `{ message: "...", farm_id?, field_ids? }`
  4. Server streams:
     - `{ type: "start" }`
     - `{ type: "intent", intent: "..." }`
     - `{ type: "chunk", content: "..." }`
     - `{ type: "complete", response: "...", proposed_tasks?, diagnoses? }`

**POST /chat/diagnose**
- Direct diagnostic endpoint (bypasses chat)
- Request: `farm_id, field_ids?`
- Response: `{ diagnoses, summary }`

---

## State Schemas

### OrchestratorState (main workflow state)

```python
class OrchestratorState(TypedDict):
    messages: Annotated[list, add_messages]  # Conversation history
    user_id: str
    farm_id: Optional[str]
    selected_field_ids: Optional[List[str]]
    current_intent: Optional[Intent]
    intent_confidence: float
    planning_horizon_days: Optional[int]
    proposed_tasks: List[ProposedTask]
    tasks_pending_confirmation: bool
    diagnoses: List[Dict[str, Any]]
    retrieved_context: Optional[str]
    graph_context: Optional[Dict[str, Any]]
    weather_forecast: Optional[Dict[str, Any]]
    response: Optional[str]
    needs_clarification: bool
    clarification_question: Optional[str]
    awaiting_user_input: bool
    workflow_complete: bool
    error: Optional[str]
```

### ProposedTask (task model)

```python
class ProposedTask(BaseModel):
    id: str
    field_id: str
    field_name: str
    category: TaskCategory
    title: str
    description: str
    detailed_instructions: str
    scheduled_date: date
    time_window: Optional[str]
    estimated_duration_minutes: Optional[int]
    priority: TaskPriority
    triggered_by_condition: Optional[str]
    triggered_by_diagnosis_confidence: Optional[float]
    resources_needed: List[str]
    estimated_cost: Optional[float]
    target_zones: Optional[List[str]]
    affected_area_hectares: Optional[float]
    rationale: str
    expected_outcome: str
    status: TaskStatus
```

---

## Data Flow Example

### User: "What should I do in the next 7 days?"

1. **Chat API** receives request, creates `OrchestratorState`
2. **Orchestrator** → `classify_intent` → Detects `TASK_PLANNING`
3. **Orchestrator** → `load_context` → Fetches weather forecast
4. **Orchestrator** → `run_diagnostic_agent` → For each field:
   - Load thresholds from Neo4j
   - Classify all vegetation indices
   - Match anomaly patterns
   - Score and resolve diagnoses
   - Get interventions
5. **Orchestrator** → `run_task_planner_agent`:
   - Convert diagnoses to task candidates
   - Add routine scouting tasks
   - Schedule based on weather suitability
   - Generate detailed instructions via LLM
   - Calculate resource requirements
6. **Orchestrator** → `generate_response`:
   - Format tasks by date
   - Add priority indicators
   - Ask for confirmation
7. **API** returns response with `proposed_tasks` and `awaiting_confirmation=true`

---

## Configuration

Required environment variables (via `app/config/config.py`):

```
ANTHROPIC_API_KEY     # For Claude API
NEO4J_URI             # e.g., bolt://localhost:7687
NEO4J_USER            # e.g., neo4j
NEO4J_PASSWORD        # Database password
WEATHER_API_KEY       # Weather API (optional)
WEATHER_API_URL       # Weather API base URL
SECRET_KEY            # For JWT authentication
ENVIRONMENT           # "development" or "production"
```

---

## Building the Knowledge Graph

Run the seeder script to populate Neo4j:

```bash
python -m app.AI_AGENTS.scripts.build_knowledge_graph
```

This creates:
- Vegetation indices (NDVI, NDRE, NDWI, etc.)
- Growth stages (BBCH 00-89)
- Stress conditions (water, nutrient, disease, temperature)
- Interventions (irrigation, fertilization, fungicide)
- Relationships (RESPONDS_TO, TREATS, PROGRESSES_TO, etc.)
- Contextual thresholds

---

## Known Issues & TODOs

1. **`core/llm.py:41`**: Uses `client.apredict()` which doesn't exist - should be `client.messages.create()`

2. **`core/embeddings.py`** and **`core/vector_store.py`**: Currently empty stubs - need implementation

3. **`services/farm_services.py`**: All services are stubs - need real implementations

4. **`agents/diagnostic/graph.py`**: Has duplicate code (lines 209-416 repeat lines 1-208)

5. **`agents/diagnostic/graph.py:26`**: Sets entry point to `load_threshold_profiles` but node is named `load_thresholds`

6. **`agents/advisory/graph.py:36-44`**: Import paths are incorrect (`app.agents.advisory` should be `app.AI_AGENTS.agents.advisory`)

---

## Extension Points

### Adding a New Agent

1. Create folder: `agents/new_agent/`
2. Define state in `state.py`
3. Implement node functions in `nodes.py`
4. Build workflow in `graph.py`
5. Add routing in orchestrator's `nodes.py`
6. Update intent classification in `router.py`

### Adding New Stress Conditions

1. Add to knowledge graph via Neo4j
2. Define index signatures (which indices respond and how)
3. Add interventions and link with `TREATS` relationship
4. Add to `build_knowledge_graph.py` for reproducibility

### Adding New Vegetation Indices

1. Add node to Neo4j: `VegetationIndex`
2. Add `HAS_EXPECTED_RANGE` relationships to growth stages
3. Add `RESPONDS_TO` relationships to stress conditions
4. Update diagnostic agent's index list

---

## Architecture Decisions

1. **LangGraph over LangChain Agents**: LangGraph provides explicit workflow control, better debugging, and checkpointing for conversation continuity.

2. **Neo4j Knowledge Graph**: Agricultural knowledge is highly relational (crop × stage × region × condition). Graph queries enable sophisticated reasoning like differential diagnosis and stress progression.

3. **Haiku for Routing, Sonnet for Analysis**: Cost/performance optimization - fast intent classification, powerful analysis.

4. **Hybrid RAG (Graph + Vector)**: Graph provides structured facts, vector search adds detailed documents.

5. **Weather-Aware Scheduling**: Agricultural tasks are weather-dependent; integrating forecasts prevents impractical recommendations.

6. **Task Confirmation Flow**: Proposed tasks require user approval before becoming actual tasks, keeping the farmer in control.
