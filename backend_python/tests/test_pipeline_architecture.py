"""Architecture tests for pipeline package interfaces."""

from __future__ import annotations

import unittest
from pathlib import Path

from conversion.models import ConversionRequest, ConversionResult, ConversionStatus
from dxf.entities import NormalizedEntity, NormalizedEntityType
from dxf.layers import LayerCatalog
from dxf.parser import DXFParseResult
from pipeline.models import PipelineStageStatus
from pipeline.processor import PipelineProcessor


class _FakeConversionClient:
    def convert(self, request: ConversionRequest) -> ConversionResult:
        return ConversionResult(
            status=ConversionStatus.COMPLETED,
            source_path=request.source_path,
            output_path=Path("converted.dxf"),
        )


class _FakeParser:
    def parse(self, dxf_path: Path) -> DXFParseResult:
        return DXFParseResult(
            source_path=dxf_path,
            layers=LayerCatalog(),
            entities=[
                NormalizedEntity(
                    entity_id="e1",
                    entity_type=NormalizedEntityType.LINE,
                    layer="A-WALL",
                    geometry={"start": [0, 0], "end": [1000, 0]},
                )
            ],
        )


class _FakeCadBuilder:
    def build_from_normalized(self, parsed: DXFParseResult):
        return {
            "documents": [
                {
                    "source_file": parsed.source_path.name,
                    "entity_count": len(parsed.entities),
                }
            ]
        }


class TestPipelineArchitecture(unittest.TestCase):
    def test_pipeline_success_path(self) -> None:
        processor = PipelineProcessor(
            conversion_client=_FakeConversionClient(),
            dxf_parser=_FakeParser(),
            cad_builder=_FakeCadBuilder(),
        )
        result = processor.process_dwf(Path("input.dwf"))
        self.assertTrue(result.ok)
        self.assertEqual(result.conversion_status, PipelineStageStatus.SUCCEEDED)
        self.assertEqual(result.parsing_status, PipelineStageStatus.SUCCEEDED)
        self.assertEqual(result.cad_model_status, PipelineStageStatus.SUCCEEDED)
        self.assertIsNotNone(result.cad_model)


if __name__ == "__main__":
    unittest.main()
