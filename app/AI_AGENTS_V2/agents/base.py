"""
Base Agent — ReAct Loop
========================
The core agent execution loop: Think -> Act -> Observe -> Repeat.

Unlike V1's rigid graph pipeline, this agent decides what to do at each step.
It has access to all tools and can call them in any order, multiple times,
or not at all. It thinks freely and explains its reasoning.

Inspired by OpenClaw's autonomous agent pattern.
"""

from typing import Dict, Any, List, Optional, Set
import json
import logging

from app.AI_AGENTS_V2.core.llm import LLMWrapper, get_analysis_llm
from app.AI_AGENTS_V2.agents.tools import TOOL_DEFINITIONS, handle_tool_call
from app.AI_AGENTS_V2.config import agent_config

logger = logging.getLogger(__name__)

# Max consecutive failures for the same tool before we tell the agent to stop
MAX_CONSECUTIVE_TOOL_FAILURES = 2


class ReActAgent:
    """
    Autonomous ReAct agent with tool-calling capabilities.

    The agent:
    1. Receives a system prompt + conversation messages
    2. Thinks about what to do
    3. Optionally calls tools
    4. Observes the results
    5. Repeats until it has a final answer

    Includes failure tracking to prevent the agent from retrying
    the same broken tool repeatedly.
    """

    def __init__(
        self,
        system_prompt: str,
        tools: Optional[List[Dict]] = None,
        llm: Optional[LLMWrapper] = None,
        max_iterations: int = None,
    ):
        self.system_prompt = system_prompt
        self.tools = tools or TOOL_DEFINITIONS
        self.llm = llm or get_analysis_llm()
        self.max_iterations = max_iterations or agent_config.max_agent_iterations

    async def run(
        self,
        messages: List[Dict[str, str]],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Execute the ReAct loop.

        Args:
            messages: Conversation history [{role, content}, ...]
            context: Additional context injected into system prompt

        Returns:
            {
                "response": str,          # final agent response
                "tool_calls_made": [...], # trace of all tool calls
                "iterations": int,        # how many loops
            }
        """
        # Build system prompt with optional context
        system = self.system_prompt
        if context:
            context_block = "\n\n## Current Context\n"
            for k, v in context.items():
                if v is not None:
                    context_block += f"- {k}: {json.dumps(v, default=str, ensure_ascii=False)[:500]}\n"
            system += context_block

        # Build message history for the LLM
        llm_messages = [{"role": "system", "content": system}]
        llm_messages.extend(messages)

        tool_trace = []
        iteration = 0
        # Track consecutive failures per tool to avoid infinite retries
        tool_failure_counts: Dict[str, int] = {}
        failed_tools: Set[str] = set()

        while iteration < self.max_iterations:
            iteration += 1
            logger.info(f"[Agent] iteration {iteration}/{self.max_iterations}")

            try:
                # Ask LLM
                response = await self.llm.ainvoke(
                    llm_messages,
                    tools=self.tools,
                )
            except Exception as e:
                logger.error(f"[Agent] LLM invocation failed: {e}", exc_info=True)
                return {
                    "response": "I encountered an issue connecting to my reasoning engine. Please try again.",
                    "tool_calls_made": tool_trace,
                    "iterations": iteration,
                    "error": str(e),
                }

            # If no tool calls, the agent is done
            if not response.has_tool_calls:
                logger.info(f"[Agent] finished after {iteration} iterations")
                return {
                    "response": response.content,
                    "tool_calls_made": tool_trace,
                    "iterations": iteration,
                }

            # Add assistant message with tool calls to history
            assistant_content = []
            if response.content:
                assistant_content.append({"type": "text", "text": response.content})
            for tc in response.tool_calls:
                assistant_content.append({
                    "type": "tool_use",
                    "id": tc.id,
                    "name": tc.name,
                    "input": tc.arguments,
                })
            llm_messages.append({"role": "assistant", "content": assistant_content})

            # Execute tool calls and collect results
            tool_results = []
            for tc in response.tool_calls:
                # Check if this tool has failed too many times
                if tc.name in failed_tools:
                    error_msg = (
                        f"Tool '{tc.name}' has failed {MAX_CONSECUTIVE_TOOL_FAILURES} times "
                        f"consecutively. Please try a different approach or provide your "
                        f"answer based on what you already know."
                    )
                    logger.warning(f"[Agent] skipping blocked tool: {tc.name}")
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": tc.id,
                        "content": json.dumps({"error": error_msg}),
                    })
                    tool_trace.append({
                        "tool": tc.name,
                        "args": tc.arguments,
                        "result_preview": error_msg,
                        "blocked": True,
                    })
                    continue

                logger.info(
                    f"[Agent] calling tool: {tc.name}"
                    f"({json.dumps(tc.arguments, default=str)[:200]})"
                )
                result = await handle_tool_call(tc.name, tc.arguments, context=context)

                # Track failures
                is_error = False
                try:
                    parsed = json.loads(result)
                    is_error = isinstance(parsed, dict) and "error" in parsed
                except (json.JSONDecodeError, TypeError):
                    pass

                if is_error:
                    tool_failure_counts[tc.name] = tool_failure_counts.get(tc.name, 0) + 1
                    if tool_failure_counts[tc.name] >= MAX_CONSECUTIVE_TOOL_FAILURES:
                        failed_tools.add(tc.name)
                        logger.warning(
                            f"[Agent] tool '{tc.name}' blocked after "
                            f"{MAX_CONSECUTIVE_TOOL_FAILURES} consecutive failures"
                        )
                else:
                    # Reset failure count on success
                    tool_failure_counts.pop(tc.name, None)

                tool_trace.append({
                    "tool": tc.name,
                    "args": tc.arguments,
                    "result_preview": result,
                })
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tc.id,
                    "content": result,
                })

            # Add tool results to message history
            llm_messages.append({"role": "user", "content": tool_results})

        # Hit max iterations
        logger.warning(f"[Agent] hit max iterations ({self.max_iterations})")
        return {
            "response": (
                "I've been working on this for a while. Let me share what "
                "I've found so far, and we can continue if needed."
            ),
            "tool_calls_made": tool_trace,
            "iterations": iteration,
        }
