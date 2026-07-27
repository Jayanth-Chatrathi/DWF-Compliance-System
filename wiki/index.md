---
tags: [index]
sources: []
---

# Wiki index

Synthesized project knowledge base for DWF-Compliance-System. Start here each session.

**Latest, as of 2026-07-22 (git `766f3a3`, merged to `main`):** three things landed since the DWG rewrite
below — (1) a relation-graph hang/OOM root-caused to a 1000x unit-scale bug plus duplicate computation
and an unbounded dedup cache, now fixed with a bbox prefilter and a `DWF_DWG_ASSUMED_UNIT` override; (2)
the Data Viewer/`/results` payload and RAG's Weaviate free-tier collection-limit bug (both independently
also fixed by a teammate, A4ityaMishra, and reconciled in the merge); (3) a full **Supabase auth** layer
(`api/auth.py`, JWT verification via `Depends(get_current_user)` on every route, `frontend/src/apiClient.js`)
— **added by a teammate on a separate branch, not this session**, and its authenticated-request path
is still unverified end-to-end (only 401-rejection behavior was confirmed; no `SUPABASE_URL` was
available to test a real login). See [[pipeline]] section 3 and [[project-status]] for detail.

**Third-generation pipeline as of 2026-07-21 (git commit `f56a4b4`): DWG-first via Aspose.CAD for
Python, no CloudConvert/DXF conversion step.** Input is `.dwg` only now (not DWF/DWFx). Root docs
(`README.md`, `SETUP.md`, `CONTRIBUTING.md`) were **not** updated for this rewrite and still describe
the old CloudConvert/DXF architecture — do not treat them as current; `wiki/architecture.md` and
`wiki/pipeline.md` are the accurate source. `backend_python/conversion/` (CloudConvert client) and
`backend_python/pipeline/processor.py` were deleted as dead code in the same commit, along with their
tests — the suite is now **160 passed / 0 failed** (the 2 CloudConvert-mock failures went away with the
tests, not a fix). See [[architecture]] and [[pipeline]] for the full DWG-first picture, and
[[project-status]] for verification detail.

**Earlier verification pass, still accurate for what it covered (2026-07-21, before the DWG rewrite)**:
architecture.md, pipeline.md, project-status.md, and known-issues-history.md were checked against the
actual current source (not just docs/archived/). Key corrections: `regulations/` is an example config,
not a code package; a full RAG/query subsystem (`backend_python/rag/`, `backend_python/query/`, `/chat`
`/query` `/rag/status` endpoints) exists and was previously undocumented; `fallback/w2d/` is confirmed
dead (and has since been deleted); frontend was redesigned. See each page's top note for detail.

- [[architecture]] — What the system does end to end (DWF/DWFx → DXF → CAD model → compliance report),
  major components (`api/`, `backend_python/*` subpackages, `frontend/`), and the repo layout.
- [[pipeline]] — Deeper detail on each pipeline stage: conversion, DXF parsing/normalization, relation
  detection, CAD/knowledge modeling, compliance evaluation, the job/API lifecycle, and determinism
  tooling.
- [[known-issues-history]] — Consolidated timeline of the old W2D binary-parser era: what broke (94%
  UNKNOWN entities, garbage coordinates from brute-force decoding), what was "fixed" (5 coordinated
  fixes), and where docs overstated completion vs. what was actually validated, ending in the 2026-07-13
  migration to the current DXF-first pipeline.
- [[project-status]] — Current state per the most recent archived docs (the 2026-07-13 migration +
  cleanup reports), what's confirmed done, and what has no archived documentation at all (must be
  checked against live code).

## Raw sources (ingested, then deleted 2026-07-21)

Root guides (still live in the repo, not deleted — kept as user-facing docs):
- `README.md` — project overview, quick start, API endpoints, job artifacts, determinism/spatial-index
  config.
- `SETUP.md` — install/config instructions for backend + frontend, deterministic testing commands.
- `INTEGRATION_GUIDE.md` — code examples for integrating the (now-fallback) `extractor` package into
  Flask/FastAPI routes, LangGraph, DB storage, batch processing.
- `CONTRIBUTING.md` — dev workflow, determinism-validation requirement for relation-engine PRs (skimmed,
  not a full ingest target but referenced for the determinism/testing convention).

`docs/archived/*.md` (25 files, historical dev artifacts from the old W2D-era pipeline and its
migration) were fully ingested into this wiki and then **deleted on 2026-07-21** along with other
confirmed-dead material (`GITHUB_PREP.md`, root `output/`, `dwf_extractor_cpp/`,
`backend_python/fallback/w2d/`, `backend/`) — see `wiki/log.md` for the deletion entry and
`wiki/known-issues-history.md` for what those files documented. Do not assume any of these paths
still exist; the content that mattered is preserved here.

See `wiki/log.md` for the ingest log.
