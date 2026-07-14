"""CLI entry point for comprehensive DWF/DWFx inspection."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from extractor.inspection import DWFInspector


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect DWF/DWFx contents without geometry decoding")
    parser.add_argument("dwf_file", help="Path to DWF or DWFx file")
    parser.add_argument("-o", "--output", default="inspection_report.json", help="JSON output path")
    parser.add_argument("-t", "--text-output", default="inspection_report.txt", help="Human-readable output path")
    args = parser.parse_args()

    input_path = Path(args.dwf_file)
    if not input_path.exists():
        print(f"File not found: {input_path}", file=sys.stderr)
        return 1

    inspector = DWFInspector()
    report = inspector.inspect(str(input_path))
    report.to_json_file(args.output)
    report.to_text_file(args.text_output)

    print(report.to_text())
    print()
    print(f"JSON report written to: {args.output}")
    print(f"Text report written to: {args.text_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
