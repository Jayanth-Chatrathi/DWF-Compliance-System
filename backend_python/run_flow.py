"""CLI entry point for the CloudConvert -> compliance LangGraph flow.

    python run_flow.py "path/to/drawing.dwf"
    python run_flow.py drawing.dwg --job-dir ../data/jobs/demo -v

Requires PYTHONPATH to include this directory (backend_python/). Reads the CloudConvert key from
CLOUDCONVERT_API_KEY, CLOUDCONVERT_API_KEY_FILE, or a local cloudconvertapi.txt.
"""

from __future__ import annotations

import argparse
import logging
import sys

from flow import run_flow

_STATUS_MARK = {"PASSED": "PASS", "FAILED": "FAIL", "WARNING": "WARN", "NOT_APPLICABLE": "N/A "}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="DWG/DWF -> DXF -> municipal compliance PDF (LangGraph flow)")
    p.add_argument("input", help="Path to a .dwg or .dwf drawing")
    p.add_argument("--job-dir", default=None, help="Output directory for artifacts (default: data/jobs/<name>-<sha8>)")
    p.add_argument("--cache-dir", default=None, help="CloudConvert cache directory (default: data/cc_cache)")
    p.add_argument("--backend", default="cache", choices=["cache", "gemini", "openai", "anthropic", "tesseract"],
                   help="Guideline-extraction backend (default: cache; 'gemini' uses Gemini vision)")
    p.add_argument("--guidelines", default=None,
                   help="Separate source for the planning certificates (e.g. the plotted .dwf). Use this "
                        "when the design is a .dwg, whose embedded certs are low-res OLE previews.")
    p.add_argument("--input-format", default=None, help="Override input format (dwf|dwg); default from extension")
    p.add_argument("-v", "--verbose", action="store_true", help="Log each pipeline stage")
    a = p.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if a.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    final = run_flow(a.input, job_dir=a.job_dir, cache_dir=a.cache_dir,
                     backend=a.backend, input_format=a.input_format, guidelines_path=a.guidelines)
    design, report = final["design"], final["report"]
    s = report.summary

    print("\n" + "=" * 68)
    print(f"  Plot {design.plot_no or '?'}    OVERALL VERDICT: {s.get('verdict')}")
    print(f"  passed={s['passed']}  failed={s['failed']}  to-verify={s['warning']}  n/a={s['not_applicable']}")
    print("-" * 68)
    for e in report.evaluations:
        print(f"  [{_STATUS_MARK.get(e.status, '?')}] {e.rule_name}  ({e.confidence:.0%})")
    print("-" * 68)
    print(f"  PDF report : {final['pdf_path']}")
    print(f"  Job dir    : {final.get('job_dir', '')}")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    sys.exit(main())
