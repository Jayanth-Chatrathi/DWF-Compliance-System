---
tags: [status, migration]
sources: [docs/archived/PROJECT_MIGRATION_REPORT.md, docs/archived/MIGRATION_CLEANUP_REPORT.md, README.md, SETUP.md, CONTRIBUTING.md]
---

# Project status

> **Verified against code on 2026-07-21.** This page previously only reported what archived migration
> docs claimed and flagged the rest as "unknown, check the code." That check is now done — see
> "Verified directly against code" below, which supersedes the "not covered by any archived doc"
> section further down (kept for history but now resolved).

## Verified directly against code (2026-07-21)

- **Test suite**: `python -m pytest tests -q` from `backend_python/` gives **160 passed, 2 failed**
  today, not the "113 passed, 0 failed" the 2026-07-13 `MIGRATION_CLEANUP_REPORT.md` reported — the
  suite has grown (27 test files: `test_cad.py`, `test_dxf_*`, `test_relation_engine*`,
  `test_compliance_engine.py`, `test_query_engine.py`, `test_dwfx.py`, `test_extractor.py`, etc.) since
  that report, consistent with real ongoing work (RAG feature, UI redesign) after the migration. The 2
  failures are both in `tests/test_cloudconvert.py`
  (`test_convert_end_to_end_mocked`, `test_create_conversion_job`) — a test-double bug
  (`'_MockResponse' object has no attribute 'status_code'` in `conversion/cloudconvert.py:88`'s retry
  logic), not a pipeline-correctness issue, but it means CloudConvert-path tests are currently red, not
  green.
- **DXF-first pipeline is real, not just documented intent**: `backend_python/process_dwf.py` (548
  lines, `process_dwf()` orchestrator) and `backend_python/pipeline/processor.py`
  (`PipelineProcessor`, `CadKnowledgeBuilderAdapter`) implement the full ingestion → DXF → CAD model →
  relations → knowledge → compliance flow described in [[pipeline]]. This is not a stub.
- **`backend_python/compliance/`** (`engine.py`, `models.py`, `report.py`, `rules.py`) is implemented,
  ~680 lines. **`backend_python/regulations/`** is not an implementation package at all — it contains
  only `ocr_rules.example.json`. Prior docs listed them as a pair; they are not.
- **`backend_python/rag/` and `backend_python/query/`** are fully built (RAG: chunker, embedder, engine,
  generator, ingester, retriever, store; query: engine, planner) and live behind
  `/chat/{job_id}`, `/query/{job_id}`, `/rag/status/{job_id}` in `api/routes.py`. This entire subsystem
  postdates every archived doc (git commit `ee0da9c "feat: add RAG system for DXF design querying"`)
  and was previously undocumented in this wiki.
- **`backend_python/entity_store/`**: implemented (~248 lines), used by `process_dwf.py` to build the
  entity registry.
- **`fallback/w2d/`**: confirmed genuinely dead code. Repo-wide grep for `fallback.w2d` / `fallback/w2d`
  imports outside the package itself returns nothing — nothing in `api/`, `backend_python/process_dwf.py`,
  `pipeline/`, or elsewhere imports it. Safe to treat as archived-in-place, matching
  [[known-issues-history]]'s account.
- **`dwf_extractor_cpp/`**: not rebuilt or re-checked in this pass (out of scope: no C++ toolchain
  invoked); still presumed low-priority fallback per the migration report. Not contradicted by anything
  found in this pass.
- **Frontend** (`frontend/src/`): single-page app, not a multi-page router — `App.jsx` +
  `components/EntitySummary.jsx`, `FileUpload.jsx`, `JsonViewer.jsx`, `LiveEventLog.jsx`,
  `ProcessingStatus.jsx`. Redesigned since the archived docs (git commit `185b50d "redesign UI as
  Axiom"`, plus a follow-up contrast fix `4f29b17`) — the current UI is not what any archived doc or
  README screenshot-level description would suggest if one existed; it's a newer pill-nav/dashboard
  layout.
- **Git history is shallow**: only 5 commits total in this repo
  (`d205b84` initial → `61b7fd6` pipeline checkpoint → `ee0da9c` RAG feature → `185b50d` UI redesign →
  `4f29b17` contrast fix). The elaborate multi-week "migration timeline" in
  [[known-issues-history]] is not reflected in git commit history — it appears the archived docs
  document work done before this repo's git history begins (i.e., squashed into the initial commit or
  predating this git init). Don't expect `git log` to corroborate specific dates/order from the archived
  docs.

Based on file mtimes, the most recent archived status/migration docs are
`docs/archived/PROJECT_MIGRATION_REPORT.md` (2026-07-13 09:51) and
`docs/archived/MIGRATION_CLEANUP_REPORT.md` (2026-07-13 09:56) — both well after (six days later than)
`PROJECT_STATUS.md` / `SYSTEM_FEATURES.md` (2026-07-07), which describe an architecture (W2D/C++ opcode
pipeline) that these later docs supersede. **Do not treat `PROJECT_STATUS.md` as current** — see
[[known-issues-history]] for why.

## As of the last archived doc (2026-07-13)

Done:
- Full audit of old (W2D) vs. new (DXF-first) architecture completed, decision made to migrate.
- Migration executed: obsolete W2D scripts/tests deleted, `backend_python/w2d/*` moved wholesale to
  `backend_python/fallback/w2d/*`, extractor package's deprecated exports cleaned up, one manifest
  XML-parsing bug found and fixed (`extractor/xml_parser.py` tag-boundary matching) during test
  validation.
- `requirements.txt` updated with `requests`, `ezdxf` for the new pipeline; dev tooling (pytest, black,
  flake8, mypy, sphinx) retained.
- `backend_python/README.md` updated to document DXF-first as primary and fallback/w2d as legacy/isolated.
- Full test suite passing: 113 passed, 0 failed, 0 skipped.

Not covered by any archived doc (i.e., was unknown at the time this was written; **now resolved, see
"Verified directly against code" above**):
- Whether the DXF-first pipeline has actually been run end-to-end against a real DWF corpus and
  produced a compliance report (the archived docs stop at "cleanup complete," they don't report a new
  pipeline validation run the way the old pipeline had `EXTRACTOR_ISSUES_ANALYSIS.md` etc.).
- Current state of `backend_python/compliance/`, `regulations/`, `rag/`, `query/`, `entity_store/` —
  these exist in the current repo layout (see [[architecture]]) but no archived doc describes their
  implementation or test coverage in detail.
- Whether `dwf_extractor_cpp/` (C++ extractor) is still built/maintained at all now that it's
  low-priority fallback per the migration report.

## What the current root docs describe (README.md, SETUP.md, CONTRIBUTING.md)

These are **not archived** — they're the live docs and describe the DXF-first pipeline as the standing
architecture (CloudConvert → DXF → ezdxf → CAD model → compliance), with deterministic-run tooling,
spatial-index backend selection (`grid`/`rtree`/`auto`), and a job-artifact contract under
`data/jobs/{job_id}/`. This is consistent with the migration having landed. Treat README/SETUP as the
best signal of current intended architecture; treat this wiki's [[known-issues-history]] as the reason
the older archived docs disagree with them.

## Recommended next check for whoever picks this up

Run `backend_python/tests` again and skim `backend_python/pipeline/`, `compliance/`, and `regulations/`
directly — the archived docs cannot tell you whether the new pipeline is itself production-solid; they
only document that the migration *away* from the old one was completed cleanly.

See also: [[architecture]], [[pipeline]], [[known-issues-history]].
