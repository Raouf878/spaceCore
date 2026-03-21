# Persistence Strategy — SpaceCore AI Agent

> Production-ready comparison across all three persistence layers.
> Based on current stack: Supabase (PostgreSQL + pgvector), Redis (Upstash), Voyage AI, Qdrant, Railway.

---

## The Three Layers

| Layer | What it stores | Lifetime | Cost sensitivity |
|---|---|---|---|
| **L1 — In-thread** | Active conversation state, ReAct steps, tool results | Minutes to hours | Low (tiny payloads) |
| **L2 — Cross-thread** | Conversation history, user/farm context, summaries | Weeks to months | Medium |
| **L3 — Diagnosis** | Full diagnosis results tied to satellite imagery date | Until next satellite pass (~weekly) | HIGH — diagnosis is expensive |

---

## L1 — In-Thread Persistence
*Within a single active conversation session.*

### What needs to be stored
- Full message history for the current thread
- Current ReAct agent state (iteration count, tool calls made)
- Intermediate tool results (so the agent doesn't re-call tools mid-conversation)
- Current intent + confidence

### Option comparison

| | Redis | Supabase SQL | Railway SQLite |
|---|---|---|---|
| **Latency** | ~1ms | ~20-50ms | ~5ms (local) |
| **Persistence** | Volatile (TTL) | Durable | Durable |
| **Concurrency** | Excellent | Good | Poor (file lock) |
| **Cost** | Free tier (Upstash 10k req/day) | Free tier (500MB) | Free (disk) |
| **Scalability** | Horizontal | Vertical → horizontal (PgBouncer) | Single instance only |
| **Setup complexity** | Low | Medium | Very low |
| **Fit for in-thread** | ✅ Perfect | ⚠️ Overkill | ❌ Not for Railway multi-instance |

### Recommendation: **Redis (Upstash)**

You already have it. Use it as the hot layer for active sessions.

```
Key pattern : thread:{thread_id}:state
TTL         : 2 hours (auto-expire idle sessions)
Payload     : JSON blob of full AgentState
```

**Why not SQLite on Railway:** Railway can spin up multiple instances — SQLite is a single-file DB, concurrent writes will corrupt it. Never use SQLite in a multi-instance Railway deployment.

**Why not Supabase directly for L1:** Every ReAct iteration (up to 15) would hit Postgres — that's 15 round-trips of 20-50ms each = 300-750ms of pure DB overhead per turn.

### What happens when user returns after hours or days?

```
User returns after 1 day to the same thread_id:
  → Redis lookup → MISS (TTL expired)
  → Fall back to Supabase SQL → HIT (always persisted)
  → Repopulate Redis with fresh 2h TTL
  → Conversation resumes from exact last message ✅
```

Redis is a **performance cache only** — Supabase is always the source of truth. A Redis miss just means one slightly slower load (~30ms), nothing is ever lost regardless of how long the user was away.

### Critical rule: write-through on every turn, not just on conversation end

If you only flush to Supabase when the conversation ends, a crash mid-session loses messages. Always write to Supabase on every turn (async is fine).

```
✅ Correct:
  Every turn → write Redis (sync, fast) + write Supabase (async, durable)

❌ Wrong:
  Every turn → write Redis only
  On end     → flush to Supabase   (crash = lost messages)
```

Your current `ConversationCheckpointer.save_thread()` already writes to Supabase on every call — this is correct behavior, keep it.

### Implementation pattern
```
On each agent turn:
  1. Load state: Redis first → Supabase fallback (repopulate Redis on miss)
  2. Run ReAct iteration
  3. Write to Redis (sync)
  4. Write to Supabase (async, fire-and-forget)

User returns after any amount of time:
  → Same flow, Redis miss is transparent to the user
```

---

## L2 — Cross-Thread Persistence
*Between different conversations, resuming context, user memory.*

### What needs to be stored
- Full conversation history per thread (for resuming)
- Compressed conversation summaries (for long-term memory injection)
- Farm context associated to a thread
- User preferences / facts learned about the user's farm
- Semantic memory: past Q&A that can be recalled by similarity

### Option comparison

| | Supabase SQL | Supabase pgvector | Qdrant + Voyage AI | Redis long-TTL | Railway SQLite |
|---|---|---|---|---|---|
| **Structured history** | ✅ Best | ⚠️ Not its purpose | ❌ | ⚠️ Memory cost | ❌ |
| **Semantic recall** | ❌ | ✅ Native | ✅ Dedicated | ❌ | ❌ |
| **Cost** | Free tier | Free (same DB) | Free tier (1GB) | $$$ at scale | Free |
| **Latency** | 20-50ms | 30-80ms (ANN search) | 10-30ms | 1ms | 5ms |
| **Scalability** | ✅ | ✅ | ✅ | ⚠️ Memory-bound | ❌ |
| **Already in stack** | ✅ Yes | ✅ Yes (extension) | ✅ Yes | ✅ Yes | ✅ Yes |

### Recommendation: **Supabase SQL + Supabase pgvector**

You already have both. Don't introduce Qdrant for this layer — pgvector on the same Supabase instance keeps it simple and free.

**Structured data → Supabase SQL** (current `agent_conversations` table is already correct)

**Semantic memory → Supabase pgvector**

```sql
-- Conversation summaries with embeddings for semantic recall
CREATE TABLE conversation_memories (
  id          UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  user_id     TEXT NOT NULL,
  farm_id     TEXT,
  summary     TEXT NOT NULL,                          -- compressed turn summary
  embedding   vector(1024),                           -- Voyage AI embed dim
  metadata    JSONB DEFAULT '{}',
  created_at  TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX ON conversation_memories
  USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
```

**Voyage AI for embeddings:** Use `voyage-3-lite` (cheapest, 1024 dims, good for domain text). Embed conversation summaries, not full histories — keeps vector count low.

```
Flow:
  On thread end:
    1. Summarize last N turns with Haiku (cheap, ~200 tokens)
    2. Embed summary with Voyage voyage-3-lite
    3. Store in conversation_memories

  On new thread (same user/farm):
    1. Embed current message
    2. ANN search conversation_memories (top 3)
    3. Inject relevant past context into system prompt
```

**Why not Qdrant for L2:** You already pay for Supabase. Adding Qdrant for user memory is a second vector store to manage for no gain. Keep Qdrant for what it's already doing (crop monitoring embeddings).

---

## L3 — Diagnosis Persistence
*Cache expensive satellite-based diagnosis results. Never re-run unless fresh data arrives.*

### What needs to be stored
- Full diagnosis output (stress conditions, confidence scores, NDVI/NDRE values)
- The satellite imagery date it was computed from
- Farm ID + crop ID + growth stage at time of diagnosis
- Intervention recommendations generated from it
- Embedding of the diagnosis narrative (for "find similar past diagnoses")

### Why this layer is critical

A single diagnostic run involves:
- Fetching satellite indices (Sentinel-2 API call)
- Neo4j query (stress condition matching)
- Claude Sonnet analysis (most expensive call)
- Intervention lookup (more Neo4j)

**This should run ONCE per satellite pass, not once per chat message.**

### The problem with Supabase SQL at scale

Diagnosis data is **time-series by nature** — one record per farm per satellite pass (~weekly). With 100 farms over 2 years that's 10,000+ rows of large JSONB payloads. Supabase SQL will:
- Bloat fast (JSONB is not compressed)
- Require manual archiving/partitioning strategy
- Mix cold historical data with hot operational data in the same DB

### Option comparison

| | Redis TTL | Supabase SQL | Qdrant (payload store) | Object storage (S3/R2) |
|---|---|---|---|---|
| **Store full diagnosis JSON** | ⚠️ Memory limit, 256MB Upstash cap | ⚠️ Bloats over time | ✅ Designed for large payloads | ✅ Infinite, cheapest |
| **Lookup by farm+date** | ✅ O(1) key lookup | ✅ Indexed | ✅ Payload filter | ⚠️ Need index elsewhere |
| **Semantic search** | ❌ | ❌ | ✅ Native (add vector later) | ❌ |
| **Scales with data growth** | ❌ | ⚠️ Needs partitioning | ✅ | ✅ |
| **Future embeddings** | ❌ | ❌ without pgvector | ✅ Just update vector field | ❌ |
| **Already in stack** | ✅ | ✅ | ✅ | ❌ |
| **Cost at scale** | $$$ | $$ | Free tier 1GB, then cheap | $ |

### Recommendation: **Qdrant (source of truth) + Redis (hot cache)**

Qdrant stores a **vector + JSON payload** per point. Right now, no embeddings — just use a zero/dummy vector and store the full diagnosis JSON as payload. When embeddings are ready later (Voyage AI), just update the vector field. **Zero migration, zero schema change.**

```
┌─────────────────────────────────────────────────────────────────┐
│  Incoming chat: "what's wrong with my field?"                   │
└───────────────────┬─────────────────────────────────────────────┘
                    │
                    ▼
        ┌─────────────────────┐
        │  Redis lookup       │  Key: diagnosis:{farm_id}:{sat_date}
        │  TTL: 24h           │  Hit → return instantly (~1ms)
        └──────────┬──────────┘
                   │ miss
                   ▼
        ┌─────────────────────┐
        │  Qdrant filter      │  farm_id + satellite_date payload filter
        │  collection:        │  Hit → load + repopulate Redis
        │  farm_diagnoses     │
        └──────────┬──────────┘
                   │ miss or stale
                   ▼
        ┌─────────────────────┐
        │  Run full diagnosis  │  Satellite → Neo4j → Claude Sonnet
        │  (expensive path)   │  Save to Qdrant + Redis
        └─────────────────────┘
```

**Qdrant point structure:**
```python
PointStruct(
    id=uuid,                          # unique point ID
    vector=[0.0] * 1024,              # dummy now → Voyage embedding later
    payload={
        "farm_id": "farm_abc",
        "satellite_date": "2026-03-21",
        "crop_id": "wheat",
        "growth_stage_id": "tillering",
        "computed_at": "2026-03-21T10:00:00Z",
        "expires_at": "2026-03-28T00:00:00Z",
        "result": { ...full diagnosis JSON... }
    }
)
```

**Lookup query (no vector search needed):**
```python
qdrant.scroll(
    collection_name="farm_diagnoses",
    scroll_filter=Filter(must=[
        FieldCondition(key="farm_id", match=MatchValue(value=farm_id)),
        FieldCondition(key="satellite_date", match=MatchValue(value=sat_date)),
    ]),
    limit=1,
)
```

**Staleness logic:**
```
is_stale(diagnosis):
  - payload.expires_at < now()                → stale, re-run
  - payload.satellite_date < latest available → stale, re-run
  - otherwise                                 → serve cached
```

**Upgrading to semantic search later (when ready):**
```python
# Just re-upsert with real embedding — no schema migration
qdrant.upsert(points=[
    PointStruct(
        id=existing_id,
        vector=voyage_client.embed(diagnosis_narrative),  # real vector
        payload=existing_payload,                          # unchanged
    )
])
```

**Semantic search use case once embeddings are on:** "Has my wheat ever had nitrogen stress in summer?" → embed query → Qdrant ANN search on `farm_diagnoses` collection → return past diagnoses instantly.

---

## Full Stack Decision Summary

| Layer | Primary store | Hot cache | Semantic (future) |
|---|---|---|---|
| L1 In-thread | Redis (TTL 2h) | — | — |
| L2 Cross-thread history | Supabase SQL | Redis (TTL 7d, last 5 threads) | pgvector (summaries) |
| L3 Diagnosis | **Qdrant** (payload store) | Redis (TTL 24h) | Qdrant native (add vector later) |

**Voyage AI model (when ready):** `voyage-3-lite` — 1024 dims, cheapest, good retrieval for agricultural domain text. Drop-in: just update the Qdrant vector field, no migration.

---

## Voyage AI — When and Why

### What Voyage AI is
An embedding model provider — converts text to vectors. **It is not a database.** It always needs a vector store behind it (Qdrant in our case). `COYAGE_API_KEY` is already in `.env`.

### Primary diagnosis access pattern (90% of traffic)
```
"What's wrong with my field?"
→ lookup: farm_id + latest satellite_date   ← structured, not semantic
→ Qdrant payload filter handles this perfectly
→ Voyage AI adds zero value here
```

### Where Voyage AI DOES add value — semantic history queries
```
"Has my wheat ever had nitrogen stress before?"
"What happened to my field last summer?"
"Show me diagnoses where NDVI dropped below 0.3"
→ these are semantic / fuzzy queries over diagnosis history
→ Voyage AI + Qdrant ANN search = perfect fit
```

### Decision: add Voyage AI only when users ask history questions

| Phase | Trigger | Action |
|---|---|---|
| **Now (MVP)** | — | Qdrant payload store, dummy zero vectors |
| **Later** | Users start asking historical/semantic questions | Embed diagnosis narratives with `voyage-3-lite`, upsert real vectors into Qdrant |

### Migration when the time comes — one-liner, no schema change
```python
# For each existing diagnosis in Qdrant:
narrative = build_narrative(diagnosis_payload)          # text summary of result
vector = voyage_client.embed([narrative])[0]            # voyage-3-lite, 1024 dims
qdrant.upsert(points=[
    PointStruct(id=existing_id, vector=vector, payload=existing_payload)
])
```
No new services. No new tables. The Qdrant collection already exists — just fill in the vectors.

**What NOT to do:**
- ❌ Railway SQLite — breaks with multiple Railway instances
- ❌ Supabase SQL for diagnosis history — JSONB bloat, no natural scaling strategy
- ❌ Qdrant for conversation memory — you already have pgvector on Supabase, don't duplicate
- ❌ Redis as primary store for diagnoses — Upstash free tier 256MB cap, too small for JSON payloads
- ❌ Re-running diagnosis on every chat message — biggest cost leak to avoid

---

## Current State vs Target

| | Current | Target |
|---|---|---|
| L1 In-thread | Supabase SQL (slow, no TTL) | Redis TTL 2h |
| L2 Cross-thread | Supabase SQL ✅ | + pgvector summaries |
| L3 Diagnosis | ❌ Not implemented | Qdrant payload store + Redis cache |
| Embeddings | Voyage AI key present, unused | Later: voyage-3-lite → Qdrant vectors |
