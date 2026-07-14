"""Pipeline orchestration for DWF -> DXF -> normalized entities -> CAD model."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Protocol

from conversion.client import ConversionClient
from conversion.models import ConversionRequest, ConversionStatus
from dxf.parser import DXFParseResult, DXFParser
from pipeline.models import PipelineConfig, PipelineResult, PipelineStageStatus

LOGGER = logging.getLogger(__name__)


class CADKnowledgeModelBuilder(Protocol):
    """Adapter interface for CAD knowledge model generation."""

    def build_from_normalized(self, parsed: DXFParseResult) -> Dict[str, Any]:
        """Build CAD knowledge model from normalized DXF parse result."""


class CadKnowledgeBuilderAdapter:
    """Reuses existing cad.knowledge module behind a new normalized interface."""

    def build_from_normalized(self, parsed: DXFParseResult) -> Dict[str, Any]:
        from cad.knowledge import KnowledgeBuilder

        # Minimal normalized -> existing CAD builder input adapter.
        sem_doc = {
            "file": parsed.source_path.name,
            "entity_count": len(parsed.entities),
            "type_counts": {},
            "average_confidence": 1.0,
            "entities": [
                {
                    "entity_id": e.entity_id,
                    "type": e.entity_type.value,
                    "primitive_type": e.entity_type.value,
                    "confidence": 1.0,
                    "evidence": list(e.evidence),
                    "geometry": dict(e.geometry),
                    "layer": e.layer,
                    "text_content": e.text_content,
                    "source": dict(e.source),
                    "source_handle": e.source_handle,
                    "properties": dict(e.properties),
                }
                for e in parsed.entities
            ],
        }

        model = KnowledgeBuilder().build({"documents": [sem_doc]})
        return model.to_dict()


class PipelineProcessor:
    """Primary orchestrator for the new architecture."""

    def __init__(
        self,
        conversion_client: ConversionClient,
        dxf_parser: DXFParser,
        cad_builder: CADKnowledgeModelBuilder | None = None,
        config: PipelineConfig | None = None,
    ) -> None:
        self._conversion = conversion_client
        self._parser = dxf_parser
        self._cad_builder = cad_builder or CadKnowledgeBuilderAdapter()
        self._config = config or PipelineConfig()

    def process_dwf(self, dwf_path: Path) -> PipelineResult:
        """Run complete processing pipeline for one DWF file."""
        result = PipelineResult(source_dwf=dwf_path)
        LOGGER.info("Pipeline start for %s", dwf_path)

        conversion = self._conversion.convert(ConversionRequest(source_path=dwf_path))
        if not conversion.ok:
            result.conversion_status = PipelineStageStatus.FAILED
            result.errors.extend(conversion.errors)
            result.warnings.extend(conversion.warnings)
            LOGGER.error("Conversion failed for %s", dwf_path)
            return result

        result.conversion_status = PipelineStageStatus.SUCCEEDED
        result.dxf_path = conversion.output_path

        if result.dxf_path is None:
            result.parsing_status = PipelineStageStatus.FAILED
            result.errors.append("Conversion returned no DXF output path")
            return result

        parsed = self._parser.parse(result.dxf_path)
        if parsed.errors:
            result.parsing_status = PipelineStageStatus.FAILED
            result.errors.extend(parsed.errors)
            if self._config.stop_on_error:
                return result
        else:
            result.parsing_status = PipelineStageStatus.SUCCEEDED

        result.warnings.extend(parsed.warnings)
        result.cad_model = self._cad_builder.build_from_normalized(parsed)
        result.cad_model_status = PipelineStageStatus.SUCCEEDED
        LOGGER.info("Pipeline completed for %s", dwf_path)
        return result


__all__ = ["CADKnowledgeModelBuilder", "PipelineProcessor"]
