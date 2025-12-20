"""
API Routers
===========
Export all API routers for the AI Agents module.
"""

from app.AI_AGENTS.api.router import chat, dashboard, tasks, farms

__all__ = ["chat", "dashboard", "tasks", "farms"]
