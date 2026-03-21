"""
LLM Wrapper — Multi-provider support
=====================================
Supports Anthropic Claude (main reasoning) and Ollama (fast routing).
Enhanced from V1 with tool-calling support for ReAct agents.
"""

from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field
import json
import logging

from anthropic import AsyncAnthropic
from app.AI_AGENTS_V2.config import agent_config

logger = logging.getLogger(__name__)

_anthropic_client: Optional[AsyncAnthropic] = None


def _get_anthropic_client() -> AsyncAnthropic:
    global _anthropic_client
    if _anthropic_client is None:
        _anthropic_client = AsyncAnthropic(api_key=agent_config.anthropic_api_key)
    return _anthropic_client


@dataclass
class ToolCall:
    """Parsed tool call from LLM response."""
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class LLMResponse:
    """Unified LLM response."""
    content: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"
    raw: Any = None

    @property
    def has_tool_calls(self) -> bool:
        return len(self.tool_calls) > 0


class LLMWrapper:
    """
    Multi-provider LLM wrapper with tool-calling support.

    Providers:
      - anthropic: Claude models via Anthropic API (supports tools)
      - ollama: Local/hosted models via Ollama (text-only, used for routing)
    """

    def __init__(
        self,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        provider: str = "anthropic",
        ollama_base_url: Optional[str] = None,
    ):
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.provider = provider
        self.ollama_base_url = ollama_base_url

    async def ainvoke(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict]] = None,
        tool_choice: Optional[Dict] = None,
    ) -> LLMResponse:
        """
        Invoke the LLM.

        Args:
            messages: List of {role, content} dicts
            tools: Tool definitions (Anthropic format) — ignored for Ollama
            tool_choice: Tool choice config — ignored for Ollama
        """
        if self.provider == "ollama":
            return await self._invoke_ollama(messages)
        return await self._invoke_anthropic(messages, tools, tool_choice)

    async def _invoke_anthropic(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict]] = None,
        tool_choice: Optional[Dict] = None,
    ) -> LLMResponse:
        client = _get_anthropic_client()

        # Separate system from conversation messages
        system = None
        api_messages = []
        for msg in messages:
            role = msg.get("role", "user") if isinstance(msg, dict) else getattr(msg, "role", "user")
            content = msg.get("content", "") if isinstance(msg, dict) else getattr(msg, "content", str(msg))

            if role == "system":
                system = content
            else:
                api_messages.append({"role": role, "content": content})

        kwargs = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "messages": api_messages,
        }
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = tools
        if tool_choice:
            kwargs["tool_choice"] = tool_choice

        response = await client.messages.create(**kwargs)

        # Parse response
        text_parts = []
        tool_calls = []
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(
                    id=block.id,
                    name=block.name,
                    arguments=block.input,
                ))

        return LLMResponse(
            content="\n".join(text_parts),
            tool_calls=tool_calls,
            stop_reason=response.stop_reason,
            raw=response,
        )

    async def _invoke_ollama(self, messages: List[Dict[str, str]]) -> LLMResponse:
        from langchain_ollama import ChatOllama
        from langchain_core.messages import HumanMessage, AIMessage, SystemMessage

        lc_messages = []
        for msg in messages:
            role = msg.get("role", "user") if isinstance(msg, dict) else getattr(msg, "role", "user")
            content = msg.get("content", "") if isinstance(msg, dict) else getattr(msg, "content", str(msg))

            if role == "system":
                lc_messages.append(SystemMessage(content=content))
            elif role == "assistant":
                lc_messages.append(AIMessage(content=content))
            else:
                lc_messages.append(HumanMessage(content=content))

        client = ChatOllama(
            base_url=self.ollama_base_url,
            model=self.model,
            temperature=self.temperature,
            num_predict=self.max_tokens,
        )
        response = await client.ainvoke(lc_messages)
        return LLMResponse(content=response.content)


# ── Factory functions ────────────────────────────────────────────────────

def get_routing_llm() -> LLMWrapper:
    """Fast, cheap LLM for intent classification."""
    if agent_config.use_ollama_for_routing:
        return LLMWrapper(
            model=agent_config.ollama_routing_model,
            temperature=agent_config.routing_temperature,
            max_tokens=agent_config.routing_max_tokens,
            provider="ollama",
            ollama_base_url=agent_config.ollama_base_url,
        )
    return LLMWrapper(
        model=agent_config.routing_fallback_model,
        temperature=agent_config.routing_temperature,
        max_tokens=agent_config.routing_max_tokens,
    )


def get_analysis_llm() -> LLMWrapper:
    """Powerful LLM for reasoning, diagnosis, free chat."""
    return LLMWrapper(
        model=agent_config.analysis_model,
        temperature=agent_config.analysis_temperature,
        max_tokens=agent_config.analysis_max_tokens,
    )
