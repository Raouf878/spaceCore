"""
Intent Router
=============
Fast intent classification for routing to specialist agents.
"""

from typing import Tuple
from app.AI_AGENTS.core.llm import get_routing_llm
from app.AI_AGENTS.agents.orchestrator.state import Intent


INTENT_CLASSIFICATION_PROMPT = """You are an intent classifier for an agricultural AI assistant.
Classify the user's message into one of these intents:

1. DIAGNOSTIC - User wants to analyze field health, understand vegetation indices, diagnose problems
   Examples: "What's wrong with my field?", "Why is NDVI low?", "Analyze field 5", "Check crop health"

2. TASK_PLANNING - User wants to generate tasks, plan activities, schedule work
   Examples: "Plan tasks for next week", "What should I do in the next 3 days?", "Generate a work plan"

3. ADVISORY - User has general questions about farming, best practices, or wants explanations
   Examples: "When should I fertilize wheat?", "What does NDRE measure?", "Best practices for corn"

4. TASK_CONFIRMATION - User is responding to proposed tasks (confirming, modifying, rejecting)
   Examples: "Looks good, confirm all", "Change the irrigation to Wednesday", "Skip task 3"

5. FIELD_STATUS - User wants a quick status overview without deep diagnosis
   Examples: "How are my fields?", "Quick status update", "Overview of farm"

6. GREETING - User is saying hello, greeting, or making casual small talk
   Examples: "Hello", "Hi there", "Good morning", "Hey", "What's up"

7. UNKNOWN - Cannot determine intent clearly

Respond with ONLY the intent name and confidence score (0.0-1.0).
Format: INTENT_NAME|CONFIDENCE

User message: {message}

Previous context: {context}
"""


class IntentRouter:
    """
    Fast intent classification using Haiku model.
    
    Routes user messages to the appropriate specialist agent based on intent.
    """
    
    def __init__(self):
        self.llm = get_routing_llm()
    
    async def classify_intent(
        self,
        message: str,
        context: str = ""
    ) -> Tuple[Intent, float]:
        """
        Classify user intent from message.

        Available agents:
        - advisory: web search, fact-finding, current events
        - code: programming tasks, debugging, code review
        - analysis: data analysis, calculations, insights
        - general: conversation, explanations, other tasks
        
        Args:
            message: User's message
            context: Recent conversation context
        
        Returns:
            Tuple of (Intent, confidence_score)
        """
        prompt = INTENT_CLASSIFICATION_PROMPT.format(
            message=message,
            context=context[:500] if context else "No previous context"
        )
        
        try:
            response = await self.llm.ainvoke([{"role": "user", "content": prompt}])
            
            # Parse response
            parts = response.content.strip().split("|")
            intent_str = parts[0].strip().upper()
            confidence = float(parts[1]) if len(parts) > 1 else 0.7
            
            # Map to Intent enum
            if intent_str in Intent.__members__:
                return Intent[intent_str], confidence
            else:
                return Intent.UNKNOWN, 0.5
                
        except Exception as e:
            print(f"Intent classification error: {e}")
            return Intent.UNKNOWN, 0.5
    
    def quick_classify(self, message: str) -> Tuple[Intent, float]:
        """
        Quick rule-based classification for common patterns.
        
        Used as a fallback or for very obvious intents.
        """
        message_lower = message.lower().strip()
        
        # Greeting patterns
        greeting_patterns = [
            'hello', 'hi', 'hey', 'good morning', 'good afternoon',
            'good evening', 'howdy', 'greetings', 'hola', 'bonjour',
            'what\'s up', 'whats up', 'sup', 'yo', 'hi there', 'hello there'
        ]
        if any(message_lower.startswith(p) or message_lower == p for p in greeting_patterns):
            return Intent.GREETING, 0.9
        
        # Advisory/Question patterns - questions about crops, farming, info
        advisory_patterns = [
            'what crop', 'what are we growing', 'crop type', 'what is planted',
            'what kind of', 'tell me about', 'what does', 'how do i', 'how to',
            'when should', 'best practice', 'recommend', 'advice', 'explain',
            'what is the', 'why is', 'information about', 'details about', 'where'
        ]
        if any(p in message_lower for p in advisory_patterns):
            return Intent.ADVISORY, 0.85
        
        # Task confirmation patterns
        confirmation_patterns = [
            'confirm', 'approve', 'looks good', 'accept all',
            'reject', 'skip', 'cancel', 'modify', 'change'
        ]
        if any(p in message_lower for p in confirmation_patterns):
            return Intent.TASK_CONFIRMATION, 0.85
        
        # Task planning patterns
        planning_patterns = [
            'plan tasks', 'generate tasks', 'what should i do',
            'schedule', 'next week', 'next 3 days', 'work plan'
        ]
        if any(p in message_lower for p in planning_patterns):
            return Intent.TASK_PLANNING, 0.85
        
        # Diagnostic patterns
        diagnostic_patterns = [
            'analyze', 'diagnose', 'what\'s wrong', 'problem',
            'check health', 'field health', 'stress', 'issue'
        ]
        if any(p in message_lower for p in diagnostic_patterns):
            return Intent.DIAGNOSTIC, 0.8
        
        # Status patterns
        status_patterns = [
            'status', 'overview', 'how are my fields', 'quick check'
        ]
        if any(p in message_lower for p in status_patterns):
            return Intent.FIELD_STATUS, 0.8
        
        # Default to unknown for LLM classification
        return Intent.UNKNOWN, 0.0


# Singleton instance
intent_router = IntentRouter()
