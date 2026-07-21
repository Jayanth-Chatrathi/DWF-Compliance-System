---
tags: [pipeline, extraction, compliance]
sources: [README.md, SETUP.md, INTEGRATION_GUIDE.md, backend_python/dwg/parser.py, backend_python/process_dwf.py]
---

# Pipeline detail

> **Rewritten 2026-07-21 for the DWG-first pipeline** (see [[architecture]]'s top note for the full
> context). Section 1 below replaces the old CloudConvert/DXF ingestion description. Sections 3-5 are
> otherwise unchanged from the previous (DXF-first) verification pass — they operate on the same
> normalized-entity schema regardless of source format, per `backend_python/dwg/parser.py`'s design.

See [[architecture]] for the top-level picture. This page covers the extraction/compliance stages in
more depth.

## 1. Ingestion (DWG, no conversion step)

- `POST /upload` accepts a `.dwg` file, saved as `data/jobs/{job_id}/input.dwg`.
- `backend_python/dwg/parser.py` (`AsposeDwgParser`) reads it directly via `aspose-cad` (Aspose.CAD for
  Python) — no CloudConvert, no DXF intermediate. Produces the same `dxf.parser.DXFParseResult` /
  `dxf.entities.NormalizedEntity` contract the old `EzdxfParser` produced, including recursive
  block/INSERT expansion (ported from `dxf/parser.py`'s transform math) and the same layer/geometry
  shape, so `geometry/`, `cad/`, `spatial/`, `knowledge/`, `compliance/` are unchanged.
- `backend_python/dwg/pages.py` (`segment_dwg_pages`) segments the already-parsed entities into
  "pages" (paper-space layouts) by grouping on Aspose's per-entity `layout_tab_name` tag — no re-read
  of the source file, unlike the old `dxf/pages.py`, which needed a paper-space/block-sheet-regex/
  spatial-clustering fallback chain to work around ezdxf's heavier layout API.
- **Known limitation:** DWG source units ($INSUNITS-equivalent) cannot currently be resolved via
  Aspose.CAD's Python API (verified: no reliable property exposes it, and geometry is not
  auto-rescaled by the library) — every DWG-sourced job assumes millimeters and emits an explicit
  warning to that effect. See `backend_python/dwg/parser.py`'s module docstring for what was tested.
- Fallback/legacy path (no longer in the main flow): `backend_python/dxf/` (ezdxf-based DXF
  parsing/page segmentation) remains in the tree; `backend_python/dwfx/` and `backend_python/
  extractor/` remain as DWF/DWFx-container introspection fallbacks. `dwf_extractor_cpp/` and
  `fallback/w2d/` were deleted 2026-07-21 (confirmed dead first) — see [[known-issues-history]].

## 2. Geometry normalization

- `backend_python/geometry/` normalizes parsed entities into a consistent schema (coordinate
  normalization, relationships). Unchanged by the DWG rewrite — operates on `pages/page_00N.json`,
  independent of what produced it.
- `backend_python/spatial/` builds a spatial index over normalized geometry — `grid` (default, no
  dependencies) or `rtree` (2-10x faster on dense pages, requires the `rtree`/libspatialindex package),
  selectable via `DWF_SPATIAL_INDEX_BACKEND` (`grid` | `rtree` | `auto`). Grid is the safe default for
  determinism comparisons.

## 3. Relationship / CAD modeling

- `backend_python/build_cad_model.py` and `backend_python/cad/*` build the CAD entity/knowledge model.
  Per the migration audit, this layer (`cad/models.py`, `entities.py`, `classifier.py`,
  `layer_classifier.py`, `spatial.py`, `topology.py`, `evidence.py`, `knowledge.py`, `matcher.py`,
  `correlator.py`, `relationships.py`, `provenance.py`, `trace.py`, `unknowns.py`) was reusable
  domain logic from the old pipeline and was kept, just re-pointed at DXF-normalized input instead of
  the old W2D semantic schema.
- `backend_python/relations/` and `build_relationships.py` run relation detection between entities
  (connected, intersecting, parallel, perpendicular, near, overlaps, contains), producing
  `relation_graph.json`.
- `backend_python/entity_store/` and `knowledge/` hold the entity registry (deterministic UUIDs) and the
  higher-level knowledge-model abstractions (`knowledge_model.json`).

## 4. Compliance evaluation

- `backend_python/compliance/` (`engine.py`, `models.py`, `report.py`, `rules.py`) evaluates the
  knowledge model against compliance rules, producing `compliance_report.json`. `backend_python/
  regulations/` is **not** part of this — it's a single example config file
  (`ocr_rules.example.json`), not an implementation package; drop it from the "evaluation layer" mental
  model.
- `backend_python/rag/` (`chunker.py`, `embedder.py`, `engine.py`, `generator.py`, `ingester.py`,
  `retriever.py`, `store.py`) and `backend_python/query/` (`engine.py`, `planner.py`) implement a
  complete retrieval-augmented query/chat layer over the knowledge model — confirmed built, not a stub,
  and wired to `POST /chat/{job_id}`, `POST /query/{job_id}`, `GET /rag/status/{job_id}` in
  `api/routes.py`. Added after the migration docs were written (git commit `ee0da9c`), so it postdates
  every archived source cited on this page.

## 5. API / job lifecycle

`api/main.py` + `routes.py` expose (confirmed by reading `api/routes.py`, 552 lines, 2026-07-21):

| Endpoint | Method | Purpose |
|---|---|---|
| `/upload` | POST | Upload a source file |
| `/process/{job_id}` | POST | Start processing a DWG job |
| `/status/{job_id}` | GET | Job status + ETA |
| `/results/{job_id}` | GET | Final results, artifacts, run manifest |
| `/events/{job_id}` | GET | Newline-delimited JSON event stream |
| `/rag/status/{job_id}` | GET | RAG ingestion/index status for a job |
| `/chat/{job_id}` | POST | Chat over a job's knowledge model (RAG) |
| `/query/{job_id}` | POST | Structured query over a job's knowledge model |

`INTEGRATION_GUIDE.md` documents integrating the (now-fallback) `extractor` package directly into a
Flask/FastAPI route, a LangGraph workflow node, batch processing, and DB storage — those examples predate
the DXF-first pivot and describe the extractor package, not the current primary pipeline entry point.
Treat them as a pattern reference for the fallback extractor, not as the current recommended integration
for new work (use the `/process` job API instead).

## Reproducibility tooling

`process_dwf.py` has its own local `_write_run_manifest()` (writes `run_manifest.json`: per-artifact
SHA256 hashes, runtime settings, entity counts) — this is what's actually live, not
`pipeline/determinism.py`'s `RunManifest` class. **Correction (2026-07-21):** `pipeline/determinism.py`
(`RunManifest`, `write_manifest`) and `pipeline/compare.py` are standalone/unused tooling — confirmed
zero live imports anywhere in the codebase outside their own module. `pipeline/processor.py`, the
CloudConvert-based orchestrator these apparently belonged to, was deleted 2026-07-21 as dead code;
`determinism.py`/`compare.py` were left in place (self-contained, no import cascade risk) but are not
part of the live pipeline. Determinism was verified directly for the new DWG pipeline instead: running
`process_dwg()` twice against the same input and diffing every output file byte-for-byte (excluding
timestamp/absolute-path/timing fields) showed no differences.
