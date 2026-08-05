"""CLI entry point for the DWG -> municipal compliance LangGraph flow.

    python run_flow.py "path/to/drawing.dwg"
    python run_flow.py drawing.dwg --backend gemini --job-dir ../data/jobs/demo -v

Requires PYTHONPATH to include this directory (backend_python/).

The 'gemini' guideline backend reads its key from
GOOGLE_API_KEY / GEMINI_API_KEY, GOOGLE_API_KEY_FILE, or a local googleapi.txt.
"""

from __future__ import annotations

import argparse
import logging
import sys

from envvars import load_dotenv

# Before importing anything that reads a setting at import time. Same settings the API server
# runs with: without this a CLI run parses unlicensed, which truncates the drawing to a fraction
# of its entities and quietly drops the whole geometry-measured compliance path -- see
# envvars.load_dotenv.
load_dotenv()

from flow import run_flow  # noqa: E402 - must follow load_dotenv()

_STATUS_MARK = {"PASSED": "PASS", "FAILED": "FAIL", "WARNING": "WARN", "NOT_APPLICABLE": "N/A "}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="DWG -> municipal compliance PDF (LangGraph flow)")
    p.add_argument("input", help="Path to a .dwg drawing")
    p.add_argument("--job-dir", default=None, help="Output directory for artifacts (default: data/jobs/<name>-<sha8>)")
    p.add_argument("--cache-dir", default=None, help="Raster/OCR cache directory (default: data/dwg_cache)")
    p.add_argument("--backend", default="cache", choices=["cache", "gemini", "openai", "anthropic", "tesseract"],
                   help="Guideline-extraction backend (default: cache; 'gemini' uses Gemini vision)")
    p.add_argument("--extraction-dir", default=None,
                   help="process_dwg.py output directory for the same drawing. Supplies "
                        "dxf_semantic.json so setback/coverage are measured from the plot "
                        "geometry instead of text callouts (default: none, annotations only)")
    p.add_argument("-v", "--verbose", action="store_true", help="Log each pipeline stage")
    a = p.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if a.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    final = run_flow(a.input, job_dir=a.job_dir, cache_dir=a.cache_dir, backend=a.backend,
                     extraction_dir=a.extraction_dir)
    design, report = final["design"], final["report"]
    site = final.get("site")
    s = report.summary

    print("\n" + "=" * 68)
    print(f"  Plot {design.plot_no or '?'}    OVERALL VERDICT: {s.get('verdict')}")
    print(f"  passed={s['passed']}  failed={s['failed']}  to-verify={s['warning']}  n/a={s['not_applicable']}")
    print("-" * 68)
    for e in report.evaluations:
        print(f"  [{_STATUS_MARK.get(e.status, '?')}] {e.rule_name}  ({e.confidence:.0%})")
    print("-" * 68)
    if site is not None:
        print(f"  Measured   : plot {site.plot_area_sqm:g} m2, built-up {site.built_up_area_sqm:g} m2 "
              f"({site.coverage_pct:g}%), edge clearances "
              + " / ".join(f"{c:g} m" for c in site.clearances_m()))
    else:
        print("  Measured   : none - setback/coverage are annotation-derived "
              "(pass --extraction-dir to measure them)")
    print(f"  PDF report : {final['pdf_path']}")
    print(f"  Job dir    : {final.get('job_dir', '')}")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    sys.exit(main())
