"""Architecture tests for conversion package interfaces."""

from __future__ import annotations

import unittest
from pathlib import Path

from conversion.cloudconvert import CloudConvertClient, CloudConvertConfig
from conversion.models import ConversionRequest, ConversionResult, ConversionStatus


class TestConversionModels(unittest.TestCase):
    def test_conversion_result_ok(self) -> None:
        result = ConversionResult(
            status=ConversionStatus.COMPLETED,
            source_path=Path("in.dwf"),
            output_path=Path("out.dxf"),
        )
        self.assertTrue(result.ok)

    def test_conversion_result_not_ok_without_output(self) -> None:
        result = ConversionResult(status=ConversionStatus.COMPLETED, source_path=Path("in.dwf"))
        self.assertFalse(result.ok)


class TestCloudConvertStub(unittest.TestCase):
    def test_cloudconvert_client_initializes(self) -> None:
        client = CloudConvertClient(CloudConvertConfig(api_key="dummy"))
        self.assertIsNotNone(client)


if __name__ == "__main__":
    unittest.main()
