"""
DWF/DWFx Extraction Intelligence Layer

A modular parser for extracting structured information from DWF and DWFx files.
Supports ZIP container extraction, XML parsing, and relationship analysis.
"""

__version__ = "1.0.0"
__author__ = "DWF Compliance System"

from .extractor import DWFExtractor
from .inspection import DWFInspector, DWFInspectionReport
from .geometry_objects import GeometryObject
from .models import (
    FileMetadata,
    Sheet,
    Resource,
    ExtractionResult,
    ResourceType
)

__all__ = [
    "DWFExtractor",
    "DWFInspector",
    "DWFInspectionReport",
    "GeometryObject",
    "FileMetadata",
    "Sheet",
    "Resource",
    "ExtractionResult",
    "ResourceType",
]
