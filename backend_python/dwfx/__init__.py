"""
DWFx Container Reader - Discovery layer for DWFx (ZIP-based) files.

Provides low-level access to DWFx archive contents without heavy parsing.
"""

from .models import DWFDocument, Sheet, Resource, ResourceType
from .container import DWFxReader

__all__ = [
    "DWFDocument",
    "Sheet",
    "Resource",
    "ResourceType",
    "DWFxReader",
]
