"""Models for document conversion pipeline steps."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional


class ConversionStatus(str, Enum):
    """Lifecycle states for a conversion job."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True)
class ConversionRequest:
    """Input request for converting a source file to DXF."""

    source_path: Path
    target_format: str = "dxf"
    source_format: Optional[str] = None
    options: Dict[str, str] = field(default_factory=dict)


@dataclass
class ConversionResult:
    """Result envelope for a conversion execution."""

    status: ConversionStatus
    source_path: Path
    output_path: Optional[Path] = None
    provider_job_id: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    metadata: Dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == ConversionStatus.COMPLETED and self.output_path is not None
