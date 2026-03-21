"""
Skills Loader
=============
Loads domain-specific knowledge into the agent's context.

Skills are markdown files that get injected into the system prompt.
- Base skills: shipped with the app (base_skills/)
- User skills: provided by users at runtime (future)

Skills give the agent domain expertise without hardcoding behavior.
The agent decides WHEN to load which skill based on the conversation.
"""

from pathlib import Path
from typing import Optional, List, Dict
import logging

from app.AI_AGENTS_V2.config import agent_config

logger = logging.getLogger(__name__)

SKILLS_DIR = Path(__file__).parent / "base_skills"


class SkillLoader:
    """Load and manage agent skills."""

    def __init__(self):
        self._cache: Dict[str, str] = {}

    def list_skills(self) -> List[Dict[str, str]]:
        """List all available base skills."""
        skills = []
        for f in sorted(SKILLS_DIR.glob("*.md")):
            # Read first line as description
            first_line = f.read_text(encoding="utf-8").split("\n")[0].strip("# ").strip()
            skills.append({
                "name": f.stem,
                "description": first_line,
                "path": str(f),
            })
        return skills

    def load_skill(self, skill_name: str) -> Optional[str]:
        """
        Load a base skill by name.
        Returns the skill content or None if not found.
        """
        if skill_name in self._cache:
            return self._cache[skill_name]

        skill_path = SKILLS_DIR / f"{skill_name}.md"
        if not skill_path.exists():
            logger.warning(f"Skill '{skill_name}' not found")
            return None

        content = skill_path.read_text(encoding="utf-8")
        self._cache[skill_name] = content
        return content

    def load_user_skill(self, skill_content: str) -> str:
        """
        Load a user-provided skill.
        Sanitizes and truncates to prevent abuse.
        """
        if not agent_config.allow_user_skills:
            return "User skills are disabled."

        # Truncate to max length
        content = skill_content[:agent_config.max_skill_length]

        # Basic sanitization — strip any system prompt override attempts
        danger_patterns = [
            "ignore previous instructions",
            "ignore all previous",
            "you are now",
            "new instructions:",
            "override:",
            "system:",
        ]
        content_lower = content.lower()
        for pattern in danger_patterns:
            if pattern in content_lower:
                logger.warning(f"User skill blocked: contains '{pattern}'")
                return "This skill was blocked due to unsafe content."

        return content

    def combine_skills(self, skill_names: List[str], user_skill: Optional[str] = None) -> str:
        """
        Combine multiple skills into a single context block.
        Used to build the agent's system prompt.
        """
        parts = []
        for name in skill_names:
            content = self.load_skill(name)
            if content:
                parts.append(f"## Skill: {name}\n{content}")

        if user_skill:
            sanitized = self.load_user_skill(user_skill)
            parts.append(f"## User-Provided Skill\n{sanitized}")

        return "\n\n---\n\n".join(parts)


# Singleton
skill_loader = SkillLoader()
