"""
Data models for DWF extraction results.

Defines the structured format for file metadata, sheets, resources, and extraction results.
"""

from dataclasses import dataclass, asdict, field
from typing import Any, List, Dict, Optional
from enum import Enum
import json


class ResourceType(Enum):
    """Enumeration of supported resource types in DWF files."""
    W2D = "W2D"
    FONT = "Font"
    IMAGE = "Image"
    THUMBNAIL = "Thumbnail"
    METADATA = "Metadata"
    UNKNOWN = "Unknown"


@dataclass
class FileMetadata:
    """Metadata about the DWF/DWFx file itself."""
    filename: str
    file_path: str
    file_size_bytes: int
    file_format: str  # "DWF" or "DWFx"
    is_container: bool  # True if DWFx (ZIP container)
    extracted_files_count: int = 0
    created_date: Optional[str] = None
    modified_date: Optional[str] = None
    has_encryption: bool = False
    compression_method: Optional[str] = None  # ZIP compression method if applicable


@dataclass
class Resource:
    """A resource file within a drawing sheet."""
    filename: str
    resource_type: ResourceType
    mime_type: str
    role: Optional[str]  # e.g., "2d streaming graphics", "font", "thumbnail"
    href: str  # Reference path in manifest
    size_bytes: int = 0
    section_id: Optional[str] = None

    def to_dict(self) -> Dict:
        """Convert to dictionary, with enum as string."""
        data = asdict(self)
        data['resource_type'] = self.resource_type.value
        return data


@dataclass
class Sheet:
    """A drawing sheet/section within the DWF file."""
    sheet_name: str
    sheet_id: str
    section_type: str  # e.g., "com.autodesk.dwf.ePlot"
    provider: Optional[str]  # e.g., "AutoCAD"
    source_file: Optional[str]  # Original DWG/DWF file name
    
    # Associated resources
    w2d_files: List[str] = field(default_factory=list)  # Graphics files
    font_files: List[str] = field(default_factory=list)  # Font files
    image_files: List[str] = field(default_factory=list)  # Images/Thumbnails
    metadata_files: List[str] = field(default_factory=list)  # XML/DSD descriptors
    other_files: List[str] = field(default_factory=list)  # Other associated files
    
    resources: List[Resource] = field(default_factory=list)

    @property
    def total_resources(self) -> int:
        """Total number of resources in this sheet."""
        return len(self.resources)


@dataclass
class ExtractionResult:
    """Complete extraction result from a DWF/DWFx file."""
    file_metadata: FileMetadata
    sheets: List[Sheet] = field(default_factory=list)
    resources: List[Resource] = field(default_factory=list)
    
    # Relationship and discovery information
    relationships_discovered: int = 0
    unique_namespaces: List[str] = field(default_factory=list)
    geometry_sources: List[str] = field(default_factory=list)  # W2D files
    geometry_objects: List[Any] = field(default_factory=list)
    drawing_units: List[str] = field(default_factory=list)
    
    # Extraction statistics
    total_resources: int = 0
    resource_type_counts: Dict[str, int] = field(default_factory=dict)
    extraction_duration_ms: float = 0.0
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        """Convert to dictionary with proper serialization."""
        data = {
            'file_metadata': asdict(self.file_metadata),
            'sheets': [asdict(sheet) for sheet in self.sheets],
            'resources': [r.to_dict() for r in self.resources],
            'relationships_discovered': self.relationships_discovered,
            'unique_namespaces': self.unique_namespaces,
            'geometry_sources': self.geometry_sources,
            'geometry_objects': [
                obj.to_dict() if hasattr(obj, 'to_dict') else obj
                for obj in self.geometry_objects
            ],
            'drawing_units': self.drawing_units,
            'total_resources': self.total_resources,
            'resource_type_counts': self.resource_type_counts,
            'extraction_duration_ms': self.extraction_duration_ms,
            'errors': self.errors,
            'warnings': self.warnings,
        }
        return data

    def to_json(self) -> str:
        """Convert to JSON string."""
        return json.dumps(self.to_dict(), indent=2)

    def to_json_file(self, output_path: str) -> None:
        """Write extraction result to JSON file."""
        with open(output_path, 'w') as f:
            f.write(self.to_json())
