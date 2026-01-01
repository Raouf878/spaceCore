# Plan: Integrate Railway-Hosted Ollama Model for Intent Classification

## Overview
Modify the LLM infrastructure to use Ollama (qwen2.5:1.5b) deployed on Railway for intent classification instead of Claude Haiku, while maintaining the existing wrapper pattern.

## Railway Endpoint
- URL: `https://ollama-production-583a.up.railway.app`
- Model: `qwen2.5:1.5b`

## Changes Required

### 1. Update Configuration (app/config/config.py)
Add new configuration settings:
```python
# Ollama settings
ollama_base_url: str = "https://ollama-production-583a.up.railway.app"
ollama_routing_model: str = "qwen2.5:1.5b"
use_ollama_for_routing: bool = True  # Toggle between Anthropic and Ollama
```

### 2. Modify LLM Wrapper (app/AI_AGENTS/core/llm.py)

**Changes needed:**

a) Add imports:
```python
from langchain_ollama import ChatOllama
```

b) Create new Ollama client getter (similar to get_client):
```python
_ollama_client = None

def get_ollama_client(base_url: str) -> ChatOllama:
    global _ollama_client
    if _ollama_client is None or _ollama_client.base_url != base_url:
        _ollama_client = ChatOllama(base_url=base_url)
    return _ollama_client
```

c) Extend LLMWrapper.__init__ to support both providers:
```python
def __init__(self, model: str, temperature: float = 0.7, max_tokens: int = 2048,
             provider: str = "anthropic", ollama_base_url: str = None):
    self.model = model
    self.temperature = temperature
    self.max_tokens = max_tokens
    self.provider = provider  # "anthropic" or "ollama"
    self.ollama_base_url = ollama_base_url
```

d) Update ainvoke method to handle both providers:
```python
async def ainvoke(self, messages: list) -> "LLMResponse":
    if self.provider == "ollama":
        # Use Ollama client
        client = get_ollama_client(self.ollama_base_url)

        # Convert messages to LangChain format
        from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
        lc_messages = []
        for message in messages:
            if isinstance(message, dict):
                role = message.get("role")
                content = message.get("content", "")
            else:
                role = getattr(message, "role", "user")
                content = getattr(message, "content", str(message))

            if role == "system":
                lc_messages.append(SystemMessage(content=content))
            elif role == "assistant":
                lc_messages.append(AIMessage(content=content))
            else:
                lc_messages.append(HumanMessage(content=content))

        # Configure Ollama with temperature and max_tokens
        client.temperature = self.temperature
        client.num_predict = self.max_tokens  # Ollama uses num_predict instead of max_tokens
        client.model = self.model

        response = await client.ainvoke(lc_messages)
        return LLMResponse(content=response.content)

    else:
        # Existing Anthropic implementation
        # [Keep existing code from lines 20-44]
```

e) Update get_routing_llm function:
```python
def get_routing_llm() -> LLMWrapper:
    settings = get_settings()
    if settings.use_ollama_for_routing:
        return LLMWrapper(
            model=settings.ollama_routing_model,
            temperature=0.3,
            max_tokens=256,
            provider="ollama",
            ollama_base_url=settings.ollama_base_url
        )
    else:
        return LLMWrapper(
            model="claude-3-5-haiku-20241022",
            temperature=0.3,
            max_tokens=256,
            provider="anthropic"
        )
```

### 3. Update Router Initialization (app/AI_AGENTS/agents/orchestrator/router.py)

**No changes needed** - The router already uses `get_routing_llm()` at line 55, so it will automatically pick up the Ollama model once llm.py is updated.

### 4. Environment Variables (.env)
Add new environment variables:
```
# Ollama Configuration
OLLAMA_BASE_URL=https://ollama-production-583a.up.railway.app
OLLAMA_ROUTING_MODEL=qwen2.5:1.5b
USE_OLLAMA_FOR_ROUTING=true
```

## Benefits of This Approach

1. **Backward Compatible**: Can easily switch between Anthropic and Ollama via config
2. **Minimal Changes**: Uses existing wrapper pattern
3. **Leverages Existing Package**: Uses already-installed langchain-ollama
4. **Centralized**: All LLM logic stays in llm.py
5. **Cost Effective**: Uses your self-hosted Ollama instead of paid API

## Testing Steps

1. Verify Railway endpoint is accessible:
   ```bash
   curl https://ollama-production-583a.up.railway.app/api/tags
   ```

2. Test the modified get_routing_llm():
   ```python
   from app.AI_AGENTS.core.llm import get_routing_llm

   llm = get_routing_llm()
   response = await llm.ainvoke([{"role": "user", "content": "Hello"}])
   print(response.content)
   ```

3. Test intent classification:
   ```python
   from app.AI_AGENTS.agents.orchestrator.router import intent_router

   intent, confidence = await intent_router.classify_intent("Hello there!")
   print(f"Intent: {intent}, Confidence: {confidence}")
   ```

## Notes

- The Ollama model (qwen2.5:1.5b) should work well for lightweight routing tasks
- Monitor response times from Railway - may be slower than Anthropic's API
- Consider adding timeout configuration for Railway calls
- The prompt in router.py (INTENT_CLASSIFICATION_PROMPT) should work with qwen2.5 without modification
- If Railway endpoint requires authentication, add API key handling to the plan

## Rollback Strategy

If issues occur, simply set `USE_OLLAMA_FOR_ROUTING=false` in .env to revert to Anthropic Claude Haiku.
