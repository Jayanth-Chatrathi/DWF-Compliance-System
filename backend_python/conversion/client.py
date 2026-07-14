"""Provider-agnostic conversion client interface."""

from __future__ import annotations

from typing import Protocol

from .models import ConversionRequest, ConversionResult


class ConversionClient(Protocol):
    """Clean interface for source-file conversion providers."""

    def submit(self, request: ConversionRequest) -> str:
        """Submit conversion and return provider job id."""

    def get_result(self, job_id: str) -> ConversionResult:
        """Return current/latest conversion result for job id."""

    def convert(self, request: ConversionRequest) -> ConversionResult:
        """Optional synchronous wrapper around submit/get_result."""
