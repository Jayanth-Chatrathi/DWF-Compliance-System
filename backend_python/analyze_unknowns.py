"""CLI: analyze UNKNOWN entities in a cad_model.json.

Usage:
    python analyze_unknowns.py cad_model.json [-o unknown_analysis.json]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cad.unknowns import analyze_unknowns


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Analyze UNKNOWN entities from a cad_model.json — reports evidence only."
    )
    parser.add_argument("cad_model", help="Path to cad_model.json")
    parser.add_argument(
        "-o", "--output", default="unknown_analysis.json",
        help="Output path (default: unknown_analysis.json)",
    )
    args = parser.parse_args()

    cad_path = Path(args.cad_model)
    if not cad_path.exists():
        print(f"File not found: {cad_path}", file=sys.stderr)
        return 1

    model = json.loads(cad_path.read_text(encoding="utf-8"))
    report = analyze_unknowns(model)
    report.to_json_file(args.output)
    print(report.to_text())
    print(f"\nJSON report → {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
