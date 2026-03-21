# AI Agents V2 — Architecture

## Overview

V2 is a ReAct-style autonomous agent system inspired by OpenClaw. Unlike V1's rigid pipeline,
agents in V2 think freely, decide their own approach, and call tools in any order.

```
Incoming Message (Web / WhatsApp / Telegram)
        │
        ▼
   ChannelAdapter → IncomingMessage
        │
        ▼
   Orchestrator
   ├── Intent Router (Ollama qwen2.5:1.5b — fast)
   │   ├── GREETING → greeting response
   │   ├── DIAGNOSTIC → ReAct agent + diagnostic tools + skills
   │   └── CHAT → ReAct agent + general skills
   │
   └── ReAct Agent (Claude Sonnet — powerful)
       ├── Think: reason about what to do
       ├── Act: call tools (any order, any number)
       │   ├── get_farm_data
       │   ├── get_field_indices
       │   ├── get_threshold_profile
       │   ├── classify_indices
       │   ├── find_matching_conditions (knowledge graph)
       │   ├── get_interventions (knowledge graph)
       │   ├── get_stress_progression
       │   ├── get_differential_diagnosis
       │   ├── get_weather_forecast (OpenMeteo)
       │   ├── analyze_weather_conditions
       │   ├── load_skill (dynamic knowledge)
       │   ├── search_knowledge_graph
       │   └── check_intervention_conflicts
       ├── Observe: process tool results
       └── Repeat until done → Response
```

## Key Differences from V1

| V1 | V2 |
|----|-----|
| Fixed LangGraph pipeline | ReAct loop — agent decides flow |
| Rigid intent → agent routing | Agent handles everything with tools |
| Pipeline nodes can't be skipped | Agent calls only what it needs |
| No skill injection | Skills loaded dynamically |
| Single weather provider | OpenMeteo (free, no key) |
| No channel abstraction | Channel-agnostic message model |
| Strict system prompts | Free-form reasoning encouraged |

## Directory Structure

```
app/AI_AGENTS_V2/
├── config.py              # Central configuration
├── ARCHITECTURE.md        # This file
│
├── agents/
│   ├── base.py            # ReAct loop engine
│   ├── orchestrator.py    # Main gateway agent
│   ├── intent.py          # Intent classification (Ollama)
│   └── tools.py           # All tool definitions + handlers
│
├── core/
│   ├── llm.py             # LLM wrapper (Anthropic + Ollama)
│   ├── weather.py         # OpenMeteo client
│   └── channel.py         # Channel abstraction
│
├── graph_db/
│   └── client.py          # Neo4j knowledge graph client
│
├── skills/
│   ├── loader.py          # Skill loading system
│   └── base_skills/       # Domain knowledge files
│       ├── crop_diagnosis.md
│       ├── intervention_planning.md
│       ├── weather_interpretation.md
│       └── general_agronomy.md
│
├── models/
│   ├── state.py           # Agent state definitions
│   └── messages.py        # API request/response models
│
├── services/
│   └── farm.py            # Farm data service (wraps V1)
│
└── api/
    ├── router.py          # FastAPI routes
    └── deps.py            # Auth & dependencies
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | /v2/chat | Main chat (sync) |
| WS | /v2/chat/ws/{thread_id} | Streaming chat |
| POST | /v2/diagnose | Direct diagnostic |
| GET | /v2/health | Health check |
| GET | /v2/skills | List available skills |

## Skills System

Skills are markdown files that get injected into the agent's system prompt.
They give the agent domain expertise without hardcoding behavior.

- **Base skills**: Shipped with the app
- **User skills**: Provided at runtime via `custom_skill` field (future)
- Skills are sanitized to prevent prompt injection

## Future: Multi-Channel Support

The system is designed for multi-channel from day one:
1. `IncomingMessage` / `OutgoingMessage` are channel-agnostic
2. `ChannelAdapter` subclasses handle protocol translation
3. The orchestrator works with unified messages
4. To add WhatsApp: implement `WhatsAppAdapter` + webhook route
