"""
Intent Router — V2
==================
Hybrid intent classification: fast rule-based + Ollama LLM fallback.
Same routing model as V1 (qwen2.5:1.5b on Railway).
"""

from typing import Tuple
import logging
import re

from app.AI_AGENTS_V2.core.llm import get_routing_llm
from app.AI_AGENTS_V2.models.state import Intent

logger = logging.getLogger(__name__)


INTENT_PROMPT = """You are an intent classifier for an agricultural AI assistant.
Classify the user's message into one of these intents:

1. DIAGNOSTIC - User wants to analyze field health, check vegetation indices, diagnose crop problems
   Examples: "What's wrong with my field?", "Analyze field health", "Why is NDVI dropping?"

2. CHAT - General conversation, questions about farming, advice, explanations
   Examples: "When should I fertilize?", "Tell me about wheat rust", "What does NDRE measure?"

3. GREETING - Hello, hi, good morning, etc.

Respond with ONLY the format: INTENT_NAME|CONFIDENCE
Example: DIAGNOSTIC|0.9

<user_message>
{message}
</user_message>

Context: {context}

Classification:"""


class IntentRouter:
    """
    Hybrid intent classification.
    Rule-based first (fast), LLM fallback (accurate).
    """

    def __init__(self):
        self.llm = get_routing_llm()

    async def classify(self, message: str, context: str = "") -> Tuple[Intent, float]:
        """Classify user intent. Returns (Intent, confidence)."""

        # Try Haiku first
        try:
            intent, confidence = await self._llm_classify(message, context)
            logger.info(f"Intent (LLM): {intent.value} @ {confidence}")
            return intent, confidence
        except Exception as e:
            logger.warning(f"LLM intent classification failed, falling back to rules: {e}")

        # Fallback to rule-based if Haiku is unavailable
        intent, confidence = self._rule_based(message)
        logger.info(f"Intent (rules fallback): {intent.value} @ {confidence}")
        if confidence > 0:
            return intent, confidence
        return Intent.CHAT, 0.5  # default to chat

    def _rule_based(self, message: str) -> Tuple[Intent, float]:
        """Fast keyword-based classification."""
        msg = message.lower().strip()

        # Greetings — only match if the message IS the greeting (nothing meaningful after it)
        greetings = [
            "hello", "hi", "hey", "good morning", "good afternoon",
            "good evening", "bonjour", "salam", "salut", "مرحبا",
        ]
        if any(re.fullmatch(rf"{re.escape(g)}[!.,\s]*", msg) for g in greetings):
            return Intent.GREETING, 0.95

        # Diagnostic
        diagnostic = [
            "analyze", "diagnose", "what's wrong", "what is wrong",
            "field health", "check health", "ndvi", "stress",
            "disease", "problem with", "why is", "declining",
            "what happened to", "condition of",
        ]
        if any(p in msg for p in diagnostic):
            return Intent.DIAGNOSTIC, 0.85

        # Everything else is chat
        return Intent.CHAT, 0.0  # 0 confidence = try LLM

    async def _llm_classify(self, message: str, context: str) -> Tuple[Intent, float]:
        """LLM-based classification using Ollama routing model."""
        # Sanitize user input to prevent prompt injection in classifier
        sanitized_msg = message[:500].replace("\n", " ")
        sanitized_ctx = (context[:500] if context else "No previous context").replace("\n", " ")

        prompt = INTENT_PROMPT.format(
            message=sanitized_msg,
            context=sanitized_ctx,
        )
        response = await self.llm.ainvoke([{"role": "user", "content": prompt}])
        content = response.content.strip()

        # Parse response safely
        intent_map = {
            "DIAGNOSTIC": Intent.DIAGNOSTIC,
            "CHAT": Intent.CHAT,
            "GREETING": Intent.GREETING,
        }

        try:
            # Extract INTENT|CONFIDENCE pattern from response
            match = re.search(r"(DIAGNOSTIC|CHAT|GREETING)\s*\|\s*([\d.]+)", content.upper())
            if match:
                intent_str = match.group(1)
                confidence = min(max(float(match.group(2)), 0.0), 1.0)
                return intent_map.get(intent_str, Intent.CHAT), confidence

            # Fallback: just look for the intent keyword anywhere
            for key, intent in intent_map.items():
                if key in content.upper():
                    return intent, 0.6
        except (ValueError, IndexError) as e:
            logger.warning(f"Failed to parse LLM intent response '{content}': {e}")

        return Intent.CHAT, 0.5


# Singleton
intent_router = IntentRouter()
