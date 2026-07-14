"""Compliance report writer helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from .models import ComplianceReport


def write_report(report: ComplianceReport, output_path: Path) -> Dict[str, Any]:
    payload = report.to_dict()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
