from anthropic import AsyncAnthropic
from app.config.config import get_settings

settings = get_settings()
_client = None

def get_client() -> AsyncAnthropic:
    global _client
    if _client is None:
        _client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    return _client

class LLMWrapper:
    def __init__(self, model: str, temperature: float = 0.7, max_tokens: int = 2048):
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
    
    async def ainvoke(self, messages: list) -> "LLMResponse":
        client = get_client()
        system = None
        anthropic_messages = []
        for message in messages:
            if isinstance(message, dict):
                role = message.get("role")
                content = message.get("content", "")
            else:
                role = getattr(message, "role", "user")
                content = getattr(message, "content", str(message))
            if role == "system":
                system = content
            else:
                anthropic_messages.append({"role": role, "content": content})
        
        kwargs = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": anthropic_messages,
        }
        if system:
            kwargs["system"] = system
        
        response = await client.messages.create(**kwargs)
        return LLMResponse(content=response.content[0].text)
class LLMResponse:
    def __init__(self, content: str):
        self.content = content

def get_routing_llm() -> LLMWrapper:
    return LLMWrapper(model="claude-3-5-haiku-20241022", temperature=0.3, max_tokens=256)


def get_analysis_llm() -> LLMWrapper:
    return LLMWrapper(model="claude-sonnet-4-20250514", temperature=0.7, max_tokens=2048)
            