"""
Data models for DWFx container representation.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Dict
import json


class ResourceType(Enum):
    """Types of resources found in DWFx files."""
    W2D = "w2d"                # 2D graphics/geometry
    FONT = "font"              # Font file
    IMAGE = "image"            # Raster image
    METADATA = "metadata"      # XML descriptor
    RELATIONSHIP = "relationship"  # .rels file
    MANIFEST = "manifest"      # manifest.xml
    UNKNOWN = "unknown"        # Unclassified


@dataclass
class Resource:
    """Represents a single file in the DWFx archive."""
    filename: str              # File name in archive
    resource_type: ResourceType  # Type classification
    mime_type: Optional[str]   # MIME type if available
    size_bytes: int            # Uncompressed size
    compressed_bytes: int      # Compressed size
    compression_method: str    # ZIP compression method
    
    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "filename": self.filename,
            "type": self.resource_type.value,
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
            "compressed_bytes": self.compressed_bytes,
            "compression_method": self.compression_method,
            "compression_ratio": (
                round(self.compressed_bytes / self.size_bytes, 3)
                if self.size_bytes > 0 else 0
            ),
        }


@dataclass
class Sheet:
    """Represents a drawing sheet in the DWFx file."""
    name: str                  # Sheet display name
    sheet_id: Optional[str] = None    # Internal sheet ID
    section_type: Optional[str] = None  # e.g., com.autodesk.dwf.ePlot
    source_file: Optional[str] = None  # Original file if known
    
    resources: List[Resource] = field(default_factory=list)
    
    @property
    def w2d_files(self) -> List[str]:
        """Get W2D geometry files in this sheet."""
        return [
            r.filename for r in self.resources 
            if r.resource_type == ResourceType.W2D
        ]
    
    @property
    def font_files(self) -> List[str]:
        """Get font files in this sheet."""
        return [
            r.filename for r in self.resources 
            if r.resource_type == ResourceType.FONT
        ]
    
    @property
    def image_files(self) -> List[str]:
        """Get image files in this sheet."""
        return [
            r.filename for r in self.resources 
            if r.resource_type == ResourceType.IMAGE
        ]
    
    @property
    def metadata_files(self) -> List[str]:
        """Get metadata files in this sheet."""
        return [
            r.filename for r in self.resources 
            if r.resource_type == ResourceType.METADATA
        ]
    
    @property
    def total_resources(self) -> int:
        """Total resources in this sheet."""
        return len(self.resources)
    
    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "name": self.name,
            "id": self.sheet_id,
            "type": self.section_type,
            "source_file": self.source_file,
            "total_resources": self.total_resources,
            "w2d_count": len(self.w2d_files),
            "font_count": len(self.font_files),
            "image_count": len(self.image_files),
            "metadata_count": len(self.metadata_files),
            "resources": [r.to_dict() for r in self.resources],
        }


@dataclass
class DWFDocument:
    """Represents a complete DWFx document with all discovered components."""
    file_path: str             # Path to DWFx file
    file_size_bytes: int       # File size
    
    metadata: Dict[str, str] = field(default_factory=dict)  # File metadata (filename, dates, etc.)
    sheets: List[Sheet] = field(default_factory=list)  # Drawing sheets
    resources: List[Resource] = field(default_factory=list)  # All resources
    geometry_files: List[str] = field(default_factory=list)  # W2D geometry files
    
    # Discovery metadata
    xml_files_found: int = 0   # Number of XML files
    total_files: int = 0       # Total files in archive
    discovery_time_ms: float = 0.0  # Time to discover
    errors: List[str] = field(default_factory=list)  # Any errors during discovery
    
    @property
    def total_sheets(self) -> int:
        """Total number of sheets."""
        return len(self.sheets)
    
    @property
    def total_resources_count(self) -> int:
        """Total number of resources."""
        return len(self.resources)
    
    @property
    def resource_types(self) -> Dict[str, int]:
        """Count of resources by type."""
        counts = {}
        for resource in self.resources:
            type_name = resource.resource_type.value
            counts[type_name] = counts.get(type_name, 0) + 1
        return counts
    
    @property
    def total_uncompressed_size(self) -> int:
        """Total uncompressed size of all resources."""
        return sum(r.size_bytes for r in self.resources)
    
    @property
    def total_compressed_size(self) -> int:
        """Total compressed size of all resources."""
        return sum(r.compressed_bytes for r in self.resources)
    
    @property
    def compression_ratio(self) -> float:
        """Overall compression ratio."""
        if self.total_uncompressed_size == 0:
            return 0.0
        return round(
            self.total_compressed_size / self.total_uncompressed_size,
            3
        )
    
    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "file": {
                "path": self.file_path,
                "size_bytes": self.file_size_bytes,
            },
            "metadata": self.metadata,
            "discovery": {
                "total_files": self.total_files,
                "xml_files": self.xml_files_found,
                "time_ms": self.discovery_time_ms,
            },
            "sheets": [s.to_dict() for s in self.sheets],
            "resources": {
                "total": self.total_resources_count,
                "by_type": self.resource_types,
                "uncompressed_bytes": self.total_uncompressed_size,
                "compressed_bytes": self.total_compressed_size,
                "compression_ratio": self.compression_ratio,
            },
            "geometry": {
                "w2d_files": self.geometry_files,
                "w2d_count": len(self.geometry_files),
            },
            "errors": self.errors,
        }
    
    def to_json(self) -> str:
        """Convert to JSON string."""
        return json.dumps(self.to_dict(), indent=2)
    
    def to_json_file(self, file_path: str) -> None:
        """Save to JSON file."""
        with open(file_path, 'w') as f:
            f.write(self.to_json())
