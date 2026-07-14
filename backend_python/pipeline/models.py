"""Pipeline models for architecture-level orchestration."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


class PipelineStageStatus(str, Enum):
    NOT_RUN = "not_run"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True)
class PipelineConfig:
    """Runtime controls for processor behavior."""

    stop_on_error: bool = True
    preserve_intermediate: bool = True


@dataclass
class PipelineResult:
    """Aggregated result of one DWF -> CAD processing execution."""

    source_dwf: Path
    conversion_status: PipelineStageStatus = PipelineStageStatus.NOT_RUN
    parsing_status: PipelineStageStatus = PipelineStageStatus.NOT_RUN
    cad_model_status: PipelineStageStatus = PipelineStageStatus.NOT_RUN
    dxf_path: Optional[Path] = None
    cad_model: Optional[Dict[str, Any]] = None
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return (
            self.conversion_status == PipelineStageStatus.SUCCEEDED
            and self.parsing_status == PipelineStageStatus.SUCCEEDED
            and self.cad_model_status == PipelineStageStatus.SUCCEEDED
        )
