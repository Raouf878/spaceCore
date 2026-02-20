from anthropic import AsyncAnthropic
from app.config.config import get_settings
from langchain_ollama import ChatOllama

settings = get_settings()
_client = None

def get_client() -> AsyncAnthropic:
    global _client
    if _client is None:
        _client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    return _client

def get_ollama_client(base_url: str, model: str, temperature: float = 0.7, num_predict: int = 2048) -> ChatOllama:
    """Create an Ollama client with the specified configuration."""
    return ChatOllama(
        base_url=base_url,
        model=model,
        temperature=temperature,
        num_predict=num_predict
    )

class LLMWrapper:
    def __init__(self, model: str, temperature: float = 0.7, max_tokens: int = 2048, provider: str = "anthropic", ollama_base_url: str = None):
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.provider = provider
        self.ollama_base_url = ollama_base_url
    
    async def ainvoke(self, messages: list) -> "LLMResponse":
        if self.provider =="ollama":
            from langchain_core.messages import HumanMessage, AIMessage, SystemMessage

            # Convert messages to LangChain format
            lc_messages = []
            for message in messages:
                if isinstance(message, dict):
                    role = message.get("role")
                    content = message.get("content", "")
                else:
                    role = getattr(message, "role", "user")
                    content = getattr(message, "content", str(message))

                if role == "user":
                    lc_messages.append(HumanMessage(content=content))
                elif role == "assistant":
                    lc_messages.append(AIMessage(content=content))
                elif role == "system":
                    lc_messages.append(SystemMessage(content=content))
                else:
                    lc_messages.append(HumanMessage(content=content))

            # Create client with all parameters
            client = get_ollama_client(
                base_url=self.ollama_base_url,
                model=self.model,
                temperature=self.temperature,
                num_predict=self.max_tokens
            )

            response = await client.ainvoke(lc_messages)
            return LLMResponse(content=response.content)
        else:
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
    settings = get_settings()
    if settings.use_ollama_for_routing:
        return LLMWrapper(model=settings.ollama_routing_model, temperature=0.3, max_tokens=256, provider="ollama", ollama_base_url=settings.ollama_base_url)
    
    else:
        return LLMWrapper(model="claude-3-5-haiku-20241022", temperature=0.3, max_tokens=256)


def get_analysis_llm() -> LLMWrapper:
    return LLMWrapper(model="claude-sonnet-4-20250514", temperature=0.7, max_tokens=2048)
            