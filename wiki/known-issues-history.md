---
tags: [history, bugs, fixes, contradictions]
sources: [docs/archived/PROJECT_STATUS.md, docs/archived/SYSTEM_FEATURES.md, docs/archived/EXTRACTOR_ISSUES_ANALYSIS.md, docs/archived/EXTRACTOR_FIXES_DETAILED.md, docs/archived/FIX_IMPLEMENTATION_LOG.md, docs/archived/FIX_IMPLEMENTATION_COMPLETE.md, docs/archived/FIXES_INDEX.md, docs/archived/README_FIXES_IMPLEMENTED.md, docs/archived/PROJECT_MIGRATION_REPORT.md, docs/archived/MIGRATION_CLEANUP_REPORT.md, docs/archived/DWFX_IMPLEMENTATION_COMPLETE.md, docs/archived/DWFX_CONTAINER_READER.md, docs/archived/BINARY_DISCOVERY_MODE.md, docs/archived/DISCOVERY_ANALYSIS_REPORT.md, docs/archived/EXTENDED_DISCOVERY_MODE.md, docs/archived/PHASE_3_COMPLETION.md, docs/archived/XML_INVENTORY_COMPLETE.md, docs/archived/EXTRACTION_INTELLIGENCE_IMPLEMENTATION.md, docs/archived/INTEGRATION_CHECKLIST.md]
---

# Known issues & history

> **Verified against code on 2026-07-21.** This page's timeline is unchanged (it documents
> docs/archived/ history, which is out of scope to re-verify against current source). One update:
> confirmed `fallback/w2d/` is genuinely dead code today — no live imports anywhere outside the package
> itself. Also note this repo's actual git history is only 5 commits and does not corroborate the
> detailed day-by-day timeline below (see [[project-status]] "Git history is shallow") — treat the
> timeline as derived from the archived docs' own internal claims, not from version control.

This consolidates the archived fix logs, issue analyses, and discovery-mode docs into one timeline, and
flags where docs contradict each other or overstate completion. Dates are archived-file mtimes
(2026-07-07 through 2026-07-13), used because most of these docs lack real internal dates.

## Timeline

**2026-07-07 (early/mid day)** — First-generation pipeline built: native C++ `dwf_extractor_cpp`
(container loading, format detection, W2D opcode-stream scanning with **stub handlers**), plus a Python
"extraction intelligence" layer (`backend_python/extractor/`, `backend_python/dwfx/`) for DWFx ZIP
discovery. `DISCOVERY_ANALYSIS_REPORT.md`, `BINARY_DISCOVERY_MODE.md`, `EXTENDED_DISCOVERY_MODE.md`,
`PHASE_3_COMPLETION.md`, `XML_INVENTORY_COMPLETE.md` document a format-agnostic binary/XML discovery
mode (`--analyze`, `--classify-internal`, `--classify-inventory`) used to reverse-engineer the DWF/DWFx
binary layout from a single 7.3MB real sample (`InitialDesignReport.dwf`) — signature scan, string
extraction, entropy analysis, per-file classification. This part held up fine and is genuinely useful
tooling.

**2026-07-07 (later)** — `PROJECT_STATUS.md` and `SYSTEM_FEATURES.md` declare the *W2D opcode parser*
itself "✅ PRODUCTION READY" / "all features operational, tested on real 7.3MB file." Read closely, both
docs' own tables admit the opcode handlers produce **no parsed geometry** ("Geometry Output: — currently
no parsed objects", "Current Limitations: ZIP extraction not yet implemented... Actual W2D opcodes: no
samples analyzed yet"). So "production ready" here means the *discovery/logging scaffolding* around the
parser was solid, not that DWF geometry extraction worked — a claim that reads more confidently than the
underlying capability.

**2026-07-08** — `EXTRACTOR_ISSUES_ANALYSIS.md` performs root-cause analysis and finds the opcode parser
was far more broken than the 07-07 status reports implied: all 11 C++ opcode handlers were empty stubs
(`pos += 0`, causing stream desync), and the Python coordinate extractor
(`backend_python/w2d/coordinate.py`) was brute-force guessing numeric encodings over raw bytes — treating
counts/flags/metadata as coordinate pairs. Result on real data: 259 of 275 entities (94%) classified
`UNKNOWN`, and "polylines" with up to 16,327 vertices scattered across the entire int16 coordinate range
(pure noise, not architecture). This directly contradicts the prior day's "production ready" framing.

**2026-07-08 (same day)** — `EXTRACTOR_FIXES_DETAILED.md`, `FIX_IMPLEMENTATION_LOG.md`,
`FIX_IMPLEMENTATION_COMPLETE.md`, `FIXES_INDEX.md`, `README_FIXES_IMPLEMENTED.md` document 5 fixes:
opcode spec database, real C++ opcode parsing (11 handlers), smart unknown-opcode skip logic, stricter
coordinate-confidence threshold (≥0.50), and a layer-name-based fallback classifier
(`backend_python/cad/layer_classifier.py`, patterns like `A-WALL` → `WALL`).

- **Contradiction / overstated completion**: `FIX_IMPLEMENTATION_COMPLETE.md`,
  `README_FIXES_IMPLEMENTED.md`, and `FIXES_INDEX.md` all headline "✅ ALL FIXES IMPLEMENTED & TESTED" /
  "PRODUCTION READY", but `FIX_IMPLEMENTATION_LOG.md`'s own checklist for the *same fixes* shows the
  end-to-end validation steps still unchecked (⏳ pending): "Rebuild CAD model", "Compare before/after
  UNKNOWN entity counts", "Regenerate SVGs and inspect for architecture patterns", "Run Phase 15
  relationship builder." What was actually tested was unit-level: the layer classifier (9/9 pattern
  tests) and code compiling/importing cleanly. The headline "85% reduction in UNKNOWN entities" and
  "point clouds → floor plans" figures throughout these docs are explicitly labeled "Expected" in the
  more careful `FIX_IMPLEMENTATION_COMPLETE.md` tables, not measured — there is no doc showing the
  corpus was actually reprocessed and the improvement confirmed.
- Net effect: the W2D/C++ binary-parsing approach was patched but its real-world effectiveness was never
  validated before the project pivoted away from it entirely five days later.

**2026-07-13 — the pivot.** `PROJECT_MIGRATION_REPORT.md` (09:51) audits the whole codebase and proposes
abandoning the W2D reverse-engineering pipeline as primary, replacing it with a DXF-first pipeline
(CloudConvert → ezdxf → CAD entities → compliance engine) — see [[architecture]]. Rationale is implicit
in the audit rather than stated outright, but lines up with the unresolved accuracy problem above: rather
than continuing to chase W2D binary-format correctness, the team switched to a standard, well-supported
DXF conversion + parser. `MIGRATION_CLEANUP_REPORT.md` (09:56, same morning) confirms the cleanup was
executed: obsolete W2D scripts and their tests deleted; `backend_python/w2d/*` moved intact to
`backend_python/fallback/w2d/*` (not deleted — preserved as an isolated fallback); extractor package's
deprecated W2D-analysis exports removed; `requests`/`ezdxf` added to `requirements.txt`; and
`python -m pytest tests` reported **113 passed, 0 failed** after the cleanup.

## What's fixed vs. still open/unclear

| Item | Status |
|---|---|
| DWFx ZIP container discovery (`backend_python/dwfx/`) | Done, tested (18/18 unit tests), still used as fallback |
| DWF/DWFx extractor package (`backend_python/extractor/`) | Done; one manifest-parsing regex bug (tag-boundary matching `Section` vs `Sections`) found and fixed during the 07-13 cleanup |
| C++ binary/XML discovery modes (`--analyze`, `--classify-internal`, `--classify-inventory`) | Working, real-file tested; low-priority fallback only now |
| C++ W2D opcode geometry parsing | Implemented per the 07-08 fix docs, but **never confirmed working end-to-end** on the real corpus before the whole approach was set aside 5 days later. Now lives only in `backend_python/fallback/w2d/` — do not assume it's correct if reactivated |
| Layer-name fallback classifier | Unit-tested (9/9), integration effectiveness on real corpus not measured |
| DXF-first pipeline (current primary) | Present in `README.md`/`SETUP.md` as the current documented architecture, and `backend_python/` layout (dxf/, geometry/, spatial/, relations/, compliance/, regulations/, rag/, entity_store/, fallback/) matches it. See [[project-status]] for how far this has actually progressed — the archived docs stop at the migration/cleanup step and don't cover the new pipeline's own maturity |

## For current-state assessment, see [[project-status]]. For the broader architecture this history explains, see [[architecture]].
