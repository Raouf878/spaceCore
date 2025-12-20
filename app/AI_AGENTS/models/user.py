"""
Models Stub
===========
Replace with your actual model implementations.
"""

from pydantic import BaseModel
from typing import Optional


class User(BaseModel):
    """User model stub."""
    id: str
    email: str
    name: str
    default_farm_id: Optional[str] = None
