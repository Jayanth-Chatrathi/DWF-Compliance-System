---
tags: [architecture, overview, pipeline]
sources: [README.md, SETUP.md, INTEGRATION_GUIDE.md, docs/archived/PROJECT_MIGRATION_REPORT.md (deleted 2026-07-21, see index), docs/archived/MIGRATION_CLEANUP_REPORT.md (deleted), docs/archived/DWFX_CONTAINER_READER.md (deleted), docs/archived/EXTRACTION_INTELLIGENCE_IMPLEMENTATION.md (deleted), docs/archived/SYSTEM_FEATURES.md (deleted), backend_python/dwg/parser.py, backend_python/dwg/ole_rasters.py, backend_python/flow/graph.py, backend_python/design/dwg_reader.py]
---

# Architecture

> **DWG-only everywhere as of 2026-07-28.** The *compliance flow* (`backend_python/flow/`, the
> LangGraph pipeline behind `run_flow.py` that produces the PDF report) was the last CloudConvert
> holdout — the notes below described only the `process_dwg.py` orchestrator. It now reads both
> halves of its input from the one DWG: the design via Aspose.CAD (`design/dwg_reader.py`) and the
> municipal certificates via `dwg/ole_rasters.py`, which lifts them out of the drawing's
> `CadOle2Frame` entities. Both halves go through Aspose.CAD — there is no native binary to
> provision (a LibreDWG dependency was tried first and removed the same day; see `wiki/log.md`). `backend_python/conversion/` (CloudConvert client) and
> `design/dxf_reader.py` are **deleted**; there is no DWF input path and no conversion step left
> anywhere in the system. See [[pipeline]] §0 for the flow and its two DWG-specific gotchas
> (dimension values live apart from their labels; a DWG embeds the neighbouring plots' certificates
> too).
>
> **Third-generation pipeline as of 2026-07-21: DWG-first via Aspose.CAD for Python (local), no
> DXF/CloudConvert step.** Input is DWG only now (not DWF/DWFx). `backend_python/dwg/parser.py`
> (`AsposeDwgParser`) reads DWG directly in-process and produces the same normalized-entity contract
> (`dxf.parser.DXFParseResult` / `dxf.entities.NormalizedEntity`) the old `dxf/parser.py`
> (`EzdxfParser`) produced, so everything downstream — `geometry/`, `cad/`, `spatial/`, `knowledge/`,
> `compliance/` — is unchanged. `backend_python/conversion/` (the CloudConvert client) and
> `pipeline/processor.py` were deleted as dead code once nothing referenced them; `dxf/parser.py`
> (ezdxf/DXF) remains in the tree as a secondary/legacy path but is no longer in the live
> upload→process flow. See `backend_python/dwg/parser.py`'s module docstring for what was verified by
> live introspection against `aspose-cad` (many of Aspose's own docs pages were unreliable to scrape)
> — notably: Aspose's Python entity/layer/block object model is solid and verified end-to-end
> (including recursive block/INSERT expansion), but there is **no verified way to resolve the source
> drawing's real unit ($INSUNITS-equivalent)** via the Python API, so all geometry is emitted assuming
> millimeters with an explicit warning rather than a silent guess — a known limitation to revisit.
>
> **Verified against code on 2026-07-21 (earlier pass, still accurate for what it covered):** the
> RAG subsystem (`backend_python/rag/`) wired to `/chat/{job_id}` and `/query/{job_id}` is real and
> live (git commit `ee0da9c`); `regulations/` is not a code package (only an example JSON config —
> real rules are in `backend_python/compliance/rules.py`); `fallback/w2d/` was confirmed dead
> (zero live imports) and has since been **deleted** (2026-07-21), along with `dwf_extractor_cpp/`,
> `docs/archived/`, and other confirmed-dead material — see [[known-issues-history]] and
> `wiki/log.md` for what was removed and why.

## What the system does

The system takes AutoCAD DWG drawing files, turns them into structured CAD/geometry data,
and evaluates that data against compliance rules. There is a FastAPI backend (`api/`, `backend_python/`)
and a React + Vite frontend (`frontend/`).

**Current (primary) pipeline** — DWG-first, via Aspose.CAD for Python (local, in-process):

```
DWG → AsposeDwgParser (backend_python/dwg/parser.py) → normalized entities
        → page/layout segmentation (dwg/pages.py, grouped by Aspose's per-entity layout tag)
        → geometry normalization → relation detection (spatial index) → spatial model
        → knowledge model → compliance report
```

This is a **third-generation architecture**, replacing the DXF-first (CloudConvert → ezdxf)
second-generation pipeline. See [[known-issues-history]] for the full story of the first- and
second-generation pipelines it replaced and why.

## Repository layout

- `api/` — FastAPI app (`main.py`, `routes.py`, `models.py`): job endpoints (`/upload`, `/process`,
  `/status`, `/events`, `/results`). `/upload` now requires a `.dwg` file. `db.py` (**new,
  2026-07-28**) is a thin `supabase-py` wrapper for account-wide Postgres persistence — no-ops (falls
  back to filesystem-only) when `SUPABASE_SERVICE_ROLE_KEY` isn't set. See "Account-wide persistence"
  below and [[pipeline]] section 5.
- `backend_python/` — core pipeline and libraries:
  - `process_dwg.py` — the live orchestrator (function `process_dwg()`; renamed from
    `process_dwf.py` on 2026-07-28).
  - `envvars.py` — settings access. All `DWF_*` variables were renamed `DWG_*` on 2026-07-28
    (`DWF_DWG_ASSUMED_UNIT` -> `DWG_ASSUMED_UNIT`); `getenv()` falls back to the old name with a
    deprecation warning so existing `.env` files keep working. Use it instead of `os.getenv` for
    project settings.
  - `dwg/` — **primary ingestion path.** `parser.py` (`AsposeDwgParser`, matches the
    `dxf.parser.DXFParser` protocol) and `pages.py` (`segment_dwg_pages`, groups already-parsed
    entities by Aspose's per-entity layout tag instead of re-reading the file like `dxf/pages.py` did).
    `ole_rasters.py` (2026-07-28) extracts the embedded municipal certificate images from
    `CadOle2Frame.binary_data`; see [[pipeline]] §0 for where they live and why a raw byte scan
    of the file does not work.
  - `flow/` — the LangGraph **compliance-report** pipeline (`graph.py`, `nodes.py`, `state.py`),
    driven by `run_flow.py` and, since 2026-07-28, by `api/routes.py::_run_compliance_flow` on every
    upload. Separate from `process_dwg.py`; DWG-only. Supporting packages:
    `design/` (DWG → `DesignModel`: `dwg_reader.py` reads annotations + dimensions via Aspose,
    `annotations.py` holds the pure text analysis), `guidelines/` (certificate images → `PlanningRules`
    via `gemini.py`, model `gemini-3.1-flash-lite`), `compliance/plot_engine.py`, `report/pdf.py`.
  - `dxf/` — ezdxf-based DXF parsing/entity models (`entities.py`, `layers.py`, `blocks.py`,
    `parser.py`, `pages.py`, `geometry.py`). `dwg/parser.py` reuses `entities.py`/`layers.py`/
    `blocks.py`/`parser.py`'s `DXFParseResult`/`DXFParser` types (format-agnostic despite the "DXF"
    name). `dxf/parser.py`'s `EzdxfParser` and `dxf/pages.py` are no longer called by the live
    orchestrator but remain in the tree as a secondary/legacy path.
  - `pipeline/` — `determinism.py` (`RunManifest`) and `compare.py` are standalone tooling, not
    actually wired into `process_dwg.py` (which has its own local `_write_run_manifest`); confirmed
    zero live imports of either. `pipeline/processor.py` (`PipelineProcessor`, a CloudConvert-based
    orchestrator scaffold, also zero live imports) was **deleted 2026-07-21** along with
    `backend_python/conversion/` (the CloudConvert client it depended on) once the DWG rewrite made
    both fully unreachable.
  - `geometry/`, `spatial/` — normalization and spatial indexing (grid or rtree backend, see
    `DWG_SPATIAL_INDEX_BACKEND`). Unchanged by the DWG rewrite — both operate on the same normalized
    JSON schema regardless of source format.
  - `relations/` — relation detection between entities (connected, intersecting, parallel,
    perpendicular, near, overlaps, contains).
  - `entity_store/`, `knowledge/` — entity registry / knowledge-model layer.
  - `compliance/` — compliance rule evaluation (`engine.py`, `models.py`, `report.py`, `rules.py`,
    ~680 lines). `regulations/` is **not code** — it holds only `ocr_rules.example.json`, a sample
    config.
  - `rag/`, `query/` — retrieval/query layer over the knowledge model, live via `POST /chat/{job_id}`,
    `POST /query/{job_id}`, `GET /rag/status/{job_id}` in `api/routes.py` (git commit `ee0da9c`).
  - `cad/` — CAD domain model, classifiers (entity type, layer-name fallback classifier), evidence/
    provenance/topology.
  - `dwfx/` and `extractor/` (the DWF/DWFx readers) were **deleted 2026-07-28** together with
    `examples/`, their three test modules, the W2D-era ad-hoc scripts that read the long-deleted
    `output/` directory, and `cad/integration.py` — all confirmed to have zero live imports.
  - `fallback/w2d/` (the old W2D binary reverse-engineering package) was **deleted 2026-07-21**
    (confirmed zero live imports beforehand) — see [[known-issues-history]].
  - `tests/` — pytest suite, **174 passing + 1 skipped as of 2026-07-28** (the skip is
    `test_ole_rasters.py`'s real-DWG integration test, which runs only when `DWG_TEST_SAMPLE` points
    at a drawing). 2026-07-28 added `test_ole_rasters.py`, `test_design_annotations.py`,
    `test_guideline_extractor.py` and `test_dwg_reader_scope.py`, and removed the DWF readers' tests
    along with their packages.
- `frontend/` — React + Vite UI, talks to the API (`NEXT_PUBLIC_API_BASE_URL`). Upload dropzone now
  accepts `.dwg` (was `.dwf`). Single root component `App.jsx` owns all page state (no router);
  `components/` holds `FileUpload.jsx`, `ProcessingStatus.jsx`, `EntitySummary.jsx`,
  `LiveEventLog.jsx` (Dashboard page), `ScanList.jsx` + `ScanDetail.jsx` (Documents page — lists past
  runs, shows a completed run's compliance report + downloadable artifacts), `ChatJobList.jsx` (**new,
  2026-07-28** — Chat page sidebar for reopening a past run's persisted conversation, Claude-style),
  `AuthForm.jsx` + `ResetPasswordForm.jsx` (Supabase auth), `AmbientBackground.jsx` +
  `VideoBackground.jsx` + `WarpTransition.jsx` (landing-page visuals, canvas-rendered to avoid an
  NVIDIA/Chromium compositor flicker bug that hit CSS blur/transform). `apiClient.js` is an axios
  instance that attaches the Supabase session JWT to every request; `supabaseClient.js` creates the
  Supabase client from `VITE_SUPABASE_URL`/`VITE_SUPABASE_ANON_KEY`.
- `data/` — local job working area (`data/jobs/{job_id}/...`), git-ignored.
- `docs/archived/` — **deleted 2026-07-21** (fully ingested into this wiki first; see [[index]]).

## Job artifacts

Each `data/jobs/{job_id}/` contains: `input.dwg`, `dxf_semantic.json` (kept as a stable artifact name
even though the source is now DWG, not DXF — see `process_dwg.py`'s module docstring), `cad_model.json`,
`entity_registry.json`, `relation_graph.json`, `building_spatial_model.json`,
`building_knowledge_model.json`, `knowledge_graph.json`, `compliance_report.json`,
`processing_report.json`, `run_manifest.json`, `status.json`, `events.json`. There is no
`converted.dxf` artifact anymore — DWG is read directly, no conversion step exists.

The compliance flow runs in a `compliance/` subdirectory (both orchestrators write a
`run_manifest.json`) and copies its own outputs up: `compliance_report.json`, `compliance_report.pdf`,
and — added 2026-07-29, only when the plot geometry reconciled against the certificate —
`site_geometry.json`, holding the measured plot boundary, building outline, per-edge setback
clearances and coverage that back the report's measured findings. It is the audit trail for those
findings, so it is exposed via `_RAW_ARTIFACTS` like the report itself. See [[pipeline]] §0
(`measure_site`) and §4.

**Account-wide persistence (added 2026-07-28, branch `feature/account-persistence`):** only
`compliance_report.json` (a few KB) is durably persisted, into a Postgres `dwf_jobs.compliance_report`
column in the team's shared Supabase project — everything else above stays a local, ephemeral scratch
file under `data/jobs/{job_id}/`, swept by a TTL sweep (`_sweep_expired_jobs()` in `api/routes.py`,
default 24h after a job reaches a terminal status, longer for jobs with no RAG ingestion) rather than
kept forever. The RAG-searchable content (chunked knowledge/compliance/spatial data) is already
durable in Weaviate independent of this, so the local artifacts are safe to delete once RAG ingestion
and the Postgres write have both happened — nothing downstream depends on them surviving longer than
that. Chat turns are persisted per-message into `dwf_chat_messages`. See [[pipeline]] section 5 for the
schema, `api/db.py`'s functions, and the migration file location.

## Determinism

The pipeline is designed to be fully deterministic given fixed configuration (same spatial-index
backend, same worker count) — this enables bitwise run comparison via `pipeline.determinism` /
`pipeline.compare`, used both for regression testing and for validating changes to the relation engine
(see `CONTRIBUTING.md`).

## For pipeline internals and the extraction/compliance detail, see [[pipeline]].
## For the history of what got built, broken, fixed, and then set aside, see [[known-issues-history]].
## For what's actually done vs. in progress right now, see [[project-status]].
