---
tags: [pipeline, extraction, compliance]
sources: [README.md, SETUP.md, backend_python/dwg/parser.py, backend_python/process_dwg.py, backend_python/dwg/ole_rasters.py, backend_python/design/dwg_reader.py, backend_python/design/annotations.py, backend_python/design/site_geometry.py, backend_python/flow/nodes.py, backend_python/flow/graph.py, backend_python/guidelines/extractor.py, backend_python/compliance/plot_engine.py, backend_python/compliance/engine.py, api/routes.py]
---

# Pipeline detail

> **Rewritten 2026-07-21 for the DWG-first pipeline** (see [[architecture]]'s top note for the full
> context). Section 1 below replaces the old CloudConvert/DXF ingestion description. Sections 3-5 are
> otherwise unchanged from the previous (DXF-first) verification pass — they operate on the same
> normalized-entity schema regardless of source format, per `backend_python/dwg/parser.py`'s design.

See [[architecture]] for the top-level picture. This page covers the extraction/compliance stages in
more depth.

## 0. The compliance flow (`flow/`) — DWG-only as of 2026-07-28

There are two orchestrators in this repo and they are easy to confuse. `process_dwg.py` (sections
1-5 below) builds the CAD/knowledge model behind `/upload`. `backend_python/flow/` is a separate,
smaller LangGraph pipeline that produces the **municipal compliance PDF**, driven by `run_flow.py`.
The flow was still CloudConvert-based until 2026-07-28; it is now DWG-only:

```
DWG ─┬─ read_drawing  (dwg/ole_rasters.py → LibreDWG → embedded certificate images)
     └─ parse_design  (design/dwg_reader.py → Aspose.CAD → DesignModel)
        → extract_rules (guidelines/ → Gemini vision → PlanningRules)
        → measure_site  (design/site_geometry.py → dxf_semantic.json → SiteGeometry)
        → evaluate      (compliance/plot_engine.py)
        → report        (report/pdf.py)
```

`run_flow.py drawing.dwg --backend gemini` writes `extraction.json`, `design.json`, `rules.json`,
`compliance_report.json/.pdf` and `run_manifest.json` into the job dir — plus `site_geometry.json`
when `--extraction-dir` was given and the plot geometry reconciled.

**`measure_site` — how extraction output reaches the report (added 2026-07-29).** Until this node
existed, *none* of `process_dwg.py`'s output reached the compliance report at all: the flow re-read
the DWG from scratch and every finding came from text annotations plus certificate OCR. `_run_pipeline`
runs `process_dwg` first and the flow second, so the extraction artifacts are already on disk in
`data/jobs/{job_id}/` — the flow simply was not given the path. It now is, as
`run_flow(..., extraction_dir=job_dir)` from `api/routes.py::_run_compliance_flow`. The node reads
`dxf_semantic.json`, finds the plot boundary polygon and the building outline drawn inside it, and
returns clear distance per plot edge, built-up area and coverage. It must run *after* `extract_rules`
because a candidate plot polygon is only adopted if it agrees with the certificate's own stated plot
area or dimensions — geometry that cannot be corroborated fails closed to the annotation path rather
than silently replacing it. `extraction_dir` is optional throughout, so `run_flow.py` on a bare DWG
behaves exactly as it did before.

**Where the certificates come from.** They are *not* `IMAGEDEF` / `CadRasterImage` references (those
store only an external filename — the image files are not shipped with the DWG) and not
`PDFUNDERLAY` (same). They are pasted-in OLE objects: each `CadOle2Frame` entity's `binary_data` is
an OLE compound document whose `CONTENTS` stream is a complete BMP of the scan. The raw DWG cannot
be byte-scanned for them, because R2004+ compresses the object stream and the compound-document
magic appears zero times in the file — Aspose decodes the section, which is what makes the payload
readable. Contrary to the expectation that DWG-embedded certificates would be low-resolution
previews, they are full-page scans and OCR cleanly.

*Superseded approach, recorded because the reasoning looked sound:* this originally shelled out to
GNU LibreDWG's `dwgread -O JSON` (streamed line by line, since a 7 MB DWG expands to ~160 MB of
JSON) on the belief that Aspose exposed no OLE payload bytes. It does. The wrong conclusion came
from an entity-type census truncated to the top 18 types, which hid the file's 6 `CadOle2Frame`
entities. Aspose yields pixel-identical images and removed a 59 MB native dependency that had to be
installed separately on every machine running the backend.

**Two things DWG-only input changed, both non-obvious:**

- *Dimension values live apart from their labels.* AutoCAD renders each dimension into an anonymous
  `*D####` block holding the arrows and the label text (e.g. an MTEXT reading `SETBACK`), while the
  measured number is `actual_measurement` on the DIMENSION entity and appears as text nowhere. The
  old CloudConvert route hid this by exploding dimensions into plain text during DXF conversion.
  `design/dwg_reader.py` re-pairs them by emitting each measurement as a synthetic annotation owned
  by its own `*D` block. Without this, every SETBACK callout is found but no distance is.
- *Only placed geometry counts.* A DWG's block table is full of definitions that are never inserted
  — the sample defines **4,012** blocks and places **188**. The unreferenced remainder here was
  three other buildings' floor plans, and reading every definition inflated the report to 32 units /
  2,616 m² (with an `office` use the plot does not have) instead of the plot's 10 units / 306.79 m².
  `iter_dwg_annotations` therefore walks only model space, the paper-space layouts, and the INSERT
  closure from them, with an all-blocks fallback if that yields nothing. Two traps: `CadImage.entities`
  is **not** model space (it held 100 entities where the `*Model_Space` *block* held 5,357), and
  paper space lives in `*Paper_Space*` blocks rather than behind the per-entity `layout_tab_name`
  tag — so both are read from the block table and merged, deduplicated by entity handle.
- *A DWG embeds the neighbours' certificates too.* The sample drawing carries plot certificates for
  both 9903 (the subject) and 9966, plus the neighbours' plot labels on the site plan. Taking the
  first recognized plot certificate mixed another plot's area/owner/survey number into the report,
  so `guidelines/extractor.py` now collects every certificate and selects the plot certificate whose
  `plot_no` matches the planning-conditions certificate (declining to enrich rather than guessing if
  none matches). For the same reason the drawing's own plot-number detection is only a *candidate
  list*: the certificate is authoritative and `compliance/plot_engine.py` reconciles against it.

**Concurrency, added 2026-07-28.** `extract_rules`'s Gemini OCR calls (`guidelines/extractor.py`)
run in a `ThreadPoolExecutor` (`DWG_OCR_WORKERS`, default 4), not a serial loop — each certificate
raster is an independent network call, so cache misses for a multi-certificate drawing are fetched
concurrently rather than one at a time. Cache/seed hits are still resolved synchronously first
(cheap local hashing); only live extraction calls are parallelized, and results are reassembled in
original raster order before selection so `_select_plot_certificate`'s "first match wins"
tiebreaking is unaffected by completion order. `read_drawing`/`parse_design` (the two graph nodes
above) remain sequential by design, not parallelized — see `flow/graph.py`'s docstring.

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
  parsing/page segmentation) remains in the tree — `dwg/parser.py` and `dwg/pages.py` reuse its
  `NormalizedEntity`/`DXFParseResult` types, which are format-agnostic despite the name.
  `backend_python/dwfx/` and `backend_python/extractor/` were deleted 2026-07-28, and
  `dwf_extractor_cpp/` and `fallback/w2d/` on 2026-07-21 (each confirmed dead first) — see
  [[known-issues-history]].

## 2. Geometry normalization

- `backend_python/geometry/` normalizes parsed entities into a consistent schema (coordinate
  normalization, relationships). Unchanged by the DWG rewrite — operates on `pages/page_00N.json`,
  independent of what produced it.
- `backend_python/spatial/` builds a spatial index over normalized geometry — `grid` (default, no
  dependencies) or `rtree` (2-10x faster on dense pages, requires the `rtree`/libspatialindex package),
  selectable via `DWG_SPATIAL_INDEX_BACKEND` (`grid` | `rtree` | `auto`). Grid is the safe default for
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

**Fixed 2026-07-22 (git `c67c9d9`): multi-hour hang / ~24GB memory crash on full-scale drawings.** Three
compounding causes, all in `backend_python/cad/knowledge.py`, `spatial.py`, and `topology.py`:
  1. A duplicate whole-drawing relation pass — `cad/knowledge.py`'s normalizer already computed it once
     silently, and `process_dwg.py` recomputed it again.
  2. An unbounded pair/edge dedup cache in `cad/topology.py`, never actually needed outside the
     (unused-in-production) incremental-graph path.
  3. A **1000x unit-scale bug**: DWG geometry from `dwg/parser.py` is assumed millimeters (see the
     `$INSUNITS` limitation above), but the real-world drawing that triggered the hang was authored in
     meters — this alone produced ~7,600 candidate neighbors per entity instead of the expected ~277,
     because every NEAR-relation distance threshold was off by 1000x.
  Fix: a bounding-box prefilter for NEAR relations in `cad/spatial.py` (cuts candidates before the
  expensive distance check), and a `DWG_ASSUMED_UNIT` env var to override the millimeter default
  for source files known to be authored in a different unit. Verified against the real multi-GB job that
  originally hung/OOM'd (see below for a further 2026-07-27 fix and optimization pass on this same area).

**Fixed 2026-07-27: a real determinism gap in the grid spatial-index backend, plus a segment-math
performance optimization.** A code-level investigation (not just doc review) after the 07-22 fix found
that `spatial/index.py`'s `_GridBackend.intersects()` returned `list(some_set_of_entity_id_strings)` —
since this repo never pins `PYTHONHASHSEED`, Python randomizes `str` hashing per process, so a fresh
`set`'s iteration order is not guaranteed identical across two separate process invocations of the exact
same input. This fed directly into `relations/engine.py`'s candidate-neighbor loop, `cad/topology.py`'s
wall-pair loop, and `cad/spatial.py`'s BFS connected-component traversal (`queue.extend(adj[cur] -
visited)` iterates another unordered set) — none of which sorted their output before serializing.
**Confirmed empirically**, not just reasoned about: running `process_dwg()` on the same fixture twice, in
two separate `python` processes, with the grid backend forced, produced a different `relation_graph.json`
edge order before the fix and byte-identical output after it (`entity_a`/`entity_b` content itself was
always correct either way, thanks to an existing `cand_id <= entity_id` invariant — only serialized
*order* was at risk, but that's still a real byte-for-byte determinism failure for the "same input, same
output" guarantee this pipeline claims). Fix: `_GridBackend.intersects()` and `_RTreeBackend.intersects()`
(`spatial/index.py`) now return `sorted(...)`, `find_connected_lines`' BFS (`cad/spatial.py`) sorts its
queue extension, and `RelationGraph.to_dict()` / `TopologyReport.to_dict()` / `ConnectedGroup.to_dict()`
additionally sort their output lists at the serialization boundary as a second, independent guarantee.
Verified: two separate-process runs against the same fixture, diffed with a normalizer that excludes only
the documented timestamp/absolute-path/timing fields, are now byte-identical under both the `grid` and
`rtree` backends (previously only `relation_graph.json`'s edge order was shown to differ pre-fix; other
outputs happened not to trigger the bug on this small fixture, but the same unsorted-set root cause
applied to all of them).

Also optimized `relations/evaluators.py`'s `_segments_intersect` and the segment-distance core of
`_min_shape_distance` (used by INTERSECTS/NEAR for POLYLINE/SPLINE entities) — these were a full
`O(segments_a × segments_b)` cross product with no pruning, the actual remaining hot path for long
arc-densified curves (`geometry/normalizer.py` can emit up to ~192 points per bulged arc segment). Added a
per-segment bounding-box prefilter (a box's distance is always a valid lower bound on the true shape
distance, so skipping pairs whose boxes can't beat the current best changes nothing about the result) plus
an early exit at exactly 0.0 for `_min_shape_distance` (touching/intersecting segments can't go lower).
Verified behavior-identical against a naive reference implementation over 4,000 randomized trials (0
mismatches) before measuring speedup: ~10.7x on `_segments_intersect` and ~6.2x on the `_min_shape_distance`
segment core, benchmarked on two ~190-segment near-parallel arc-densified curves (the realistic worst case
for this code path). Full 160-test suite still passes unchanged.
  originally hung.
- `backend_python/entity_store/` and `knowledge/` hold the entity registry (deterministic UUIDs) and the
  higher-level knowledge-model abstractions (`knowledge_model.json`).

**Wasted work audit, 2026-07-29.** A sweep of every artifact against its actual readers, measured
on job `c2d1b079` (7 MB DWG). Two items were fixed, three remain as known dead weight:

- **Fixed — `cad_model.json`'s wall topology was 2.1 GB of provably wrong data.**
  `documents[].topology.wall_relationships` held **12,382,776** entries, exactly C(4977,2), every
  one saying `"connected"`. `cad/entities.py`'s `Wall.to_dict()` puts `start`/`end` at the top
  level, but `cad/topology.py` read `w["geometry"]["start"]` — absent, so **every wall defaulted to
  a zero-length segment at the origin**. That explains all four symptoms at once: every pair
  "connected" (`_snapped([0,0],[0,0])` is always true), the spatial broad-phase inert (identical
  bounds), `parallel_wall_count`/`perpendicular_wall_count` **0** (no angle from a zero-length
  segment), and `opening_candidates` **0** (the `pt != [0.0, 0.0]` guard discarded every endpoint).
  Note the second bug the first was hiding: wall points are 3D `[x, y, z]` and
  `spatial.bounds.bounds_from_point` unpacks two ordinates, so the endpoint-gap loop **had never
  executed on real data** and raised as soon as the geometry fix let real points reach it. Both are
  fixed together (`_wall_endpoints` accepts either dict shape, `_xy` truncates to the plane, walls
  with unreadable geometry are dropped rather than defaulted). Result on the sample: 46.9 s → 8.4 s,
  2,148 MB → 22.9 MB, and real numbers — 87,666 connected / 16,697 parallel / 22,601 perpendicular
  / 2,511 opening candidates. `tests/test_cad.py`'s fixture had emitted *both* dict shapes, so it
  exercised a shape nothing produces; it now emits exactly `Wall.to_dict()`'s, with 3D points.
- **Fixed — RAG ingestion parsed 2,831 MB to use 0.63 MB.** `rag/chunker.py` reads only layer names
  and text labels out of `cad_model.json` (0.022% of it), at 13.7 s and a multi-gigabyte memory
  spike per job. `process_dwg.py` now writes those fields into `cad_model_summary.json` as a
  `documents[]` digest (~10 KB) and the chunker prefers it, falling back to the full file for jobs
  processed earlier. Chunks are byte-identical either way; the read is ~1300x faster.
- **Still dead, left in place:** `relation_graph.json` (191 MB, 783,379 edges, 15.4 s) is read by
  nothing but the download button; `spatial_debug.json` (5.7 MB) is read by nothing and is not even
  downloadable — **but it is the only place the actual room polygon coordinates are stored**
  (`building_spatial_model.json` keeps only boundary wall ids, centroid and area), so it should be
  folded into the spatial model rather than deleted; `knowledge_graph.json` (1.4 MB) is byte-identical
  to the copy already embedded inside `building_knowledge_model.json`; and `evidence_records`,
  `line_groups` and `room_candidates` inside `cad_model.json` have no readers at all.

Net effect of the two fixes on the sample job: artifacts **3,082 MB → 301 MB (90% smaller)**,
`process_dwg` end-to-end **137.4 s → 28.3 s**, with identical compliance output.

## 4. Compliance evaluation

- `backend_python/compliance/` holds **two** engines answering different questions. `plot_engine.py`
  evaluates the municipal *plot planning* rules (height, use, mezzanine, setback, parking, corridor
  frontage, coverage, plot corroboration) against a `DesignModel` + `PlanningRules`, and is what
  produces the `compliance_report.json` the app and the PDF actually use — it runs inside the flow
  (§0). `engine.py` evaluates the *knowledge model* for interior egress (corridor/door widths, exit
  presence, accessibility clearance) using `rules.py`'s thresholds; it is currently **disabled**
  (`process_dwg` runs with `skip_compliance=True`) and should stay that way — see the note below.
  Both emit the same `compliance.models.ComplianceReport` shape. `backend_python/regulations/` is
  **not** part of this — it's a single example config file (`ocr_rules.example.json`), not an
  implementation package; drop it from the "evaluation layer" mental model.
- **Geometry-backed plot rules (2026-07-29, branch `feature/geometry-backed-compliance`).** Three of
  `plot_engine.py`'s findings are now measured rather than read off text, via `measure_site` (§0):
  - `R-PLOT-SETBACK` reports the clear distance from the plot boundary to the building outline for
    **every** plot edge, at 0.85 confidence, instead of the modal value of the SETBACK callouts at
    0.6 with a "verify manually" note. This is not a cosmetic upgrade: on the sample submission the
    24 SETBACK callouts are modally 3 m and the old rule **passed**, while the measured clearances
    are 3.000 / 0.000 / 0.000 / 1.930 m and the rule now **fails**. A callout states a design
    dimension; it is not the minimum clear setback. Because the conditions exempt the road frontage
    and geometry cannot say which edge that is, the rule exempts the single most favourable edge and
    tests the rest — so a FAILED verdict holds under every possible frontage assignment. Certificate
    conditions permitting construction adjacent to a neighbouring plot are quoted in the
    recommendation but deliberately **not** applied automatically (matching requires both a proximity
    word and a boundary word: on the sample, matching either alone pulls in "…(QR Code attached)").
    Breaches are *described* in two groups, though both still count toward the verdict: an edge at
    zero clearance is built hard against the boundary — which the adjacency condition may expressly
    permit — while an edge merely short of the requirement has no such reading. On the sample that
    is **one** genuine shortfall (1.914 m against 3.0 m) plus **one** deliberately attached party
    wall, not "two edges within 3 m" as the first implementation reported while simultaneously
    quoting the condition permitting one of them. `observed_m` headlines the shortfall for the same
    reason, falling back to the tightest regulated edge when there is no shortfall.
    The clearances come from the view that constrains the building most, not the view coverage was
    measured on: a setback binds on the tightest storey. On the sample the coverage view measures
    1.93 m to one side while another storey measures 1.914 m.
  - `R-PLOT-COVERAGE` reports measured built-up area within the plot and the resulting percentage
    (518.64 m² of 645.00 m², 80.4% on the sample) instead of `NOT_APPLICABLE` / "built-up percentage
    not found in vector text". It stays informational — the coverage cap lives in the approved
    area-requirements manual, not the plot conditions — but there is now a number to check. The
    figure is the **greatest** built extent within the plot, deliberately not "the ground floor":
    on the sample the mezzanine outline beats the ground floor by 0.64 m², and the drawing's
    floor-plan titles (`GROUND FLOOR PLAN`, `MEZZANINE FLOOR PLAN`, …) all sit at one coordinate
    inside an unplaced block, so a view cannot be tied to a storey spatially. Greatest-extent is the
    right quantity regardless: a mezzanine that oversails the ground floor really does cover more
    plot.
  - `R-PLOT-AREA-CORROBORATION` is new: does the drawing's plot boundary agree with the certificate's
    stated area and dimensions? It catches a failure mode nothing else here would — a DWG embeds the
    *neighbours'* certificates too (§0), so the OCR step can pair a design with the wrong one. On the
    sample both independently give 645.00 m² / 30.0 × 21.5 m, so it passes at 0.95.
  Each falls back to the previous annotation-derived behaviour when the geometry is unavailable or
  cannot be reconciled, so the report degrades in confidence rather than in correctness. The measured
  polygons are written to `site_geometry.json` and exposed as a downloadable artifact, so any
  measured finding is auditable back to the entity ids it came from.
- **Two latent bugs this surfaced, both about numbers being silently dropped.** (1) `report/pdf.py`
  picked evidence values by `or`-chaining (`ev.get("observed") or ev.get("observed_m") or ...`),
  which drops a measured clearance of `0.0` as falsy — precisely the finding most worth printing.
  Replaced with a presence check. (2) `rag/chunker.py::_chunk_compliance` read only `engine.py`'s
  millimetre `measured`/`required` evidence keys, so every one of `plot_engine.py`'s findings reached
  the retriever as a bare status with no number attached — the chat assistant could not quote a
  setback or coverage figure the report already had. It now also reads `observed_m`/`required_m`
  (metres) and `observed_pct`. Both were pre-existing, and both only became visible once there were
  real measurements to lose.
- **Why the egress engine stays disabled, measured rather than assumed.** Running `engine.py` against
  a real job's `building_knowledge_model.json` (job `c2d1b079`) produces **501 evaluations, 255 of
  them FAILED**, and essentially all of the failures are artifacts of upstream data quality, not
  design defects. `R-DOOR-MIN-WIDTH` fails 160 times because `cad_model.json`'s DOOR entities are
  individual primitives of a door *symbol* (median bounding-box long side **76.6 mm**; 963 of them
  for a couple of dozen real doors), so `_derive_width_from_geometry` returns ~50 mm against a 900 mm
  rule. `R-EMERGENCY-EXIT-PRESENCE` fails 95 times because room→door attribution is empty — the
  spatial model itself warns that **1515 of 2339** door/window entities matched no wall.
  `R-ACCESSIBILITY-CLEARANCE` "passes" 199 times at the sentinel `99999.0`, which means *no obstacles
  found*, i.e. a vacuous pass. `R-CORRIDOR-MIN-WIDTH` is `NOT_APPLICABLE` because polygonized rooms
  are named `room_001`…`room_102` and carry no labels at all. Merging this into the municipal report
  would flip a CONDITIONAL verdict to NON_COMPLIANT on fabricated failures. **The blocker is the data,
  not the engine** — fixing it means fixing opening detection and room labelling upstream (see the
  next bullet), not re-enabling `skip_compliance`.
- **Why room labels cannot currently be joined to room geometry (verified 2026-07-29).** Two
  independent gaps. (1) `cad_model.json`'s 2,748 `text_labels` all carry `position: [0, 0]` — a real
  bug; the same TEXT/MTEXT entities have correct `insert` coordinates in `dxf_semantic.json` — and
  `entity_registry.json` contains only LINE/POLYLINE/ARC/CIRCLE/SPLINE, no text at all, so the
  knowledge model's rooms are structurally anonymous. (2) Even with positions the join fails today:
  point-in-polygon of all 13 tenancy labels (SHOP-01…04, STORE, STUDIO, MEZZANINE-01…04) against all
  102 detected room polygons yields **zero** hits, because the polygonizer is not finding the
  tenancies. In the ground-floor-plan region it produces 57 faces from 3,193 wall edges, the largest
  a 52 m² sliver 1.54 m wide, the rest toilet-sized (1.7–16 m²) and wall-cavity slivers — while the
  actual shops are 50–57 m² each. Geometry-derived room and unit counts are therefore **not**
  available, and the annotation-derived unit list remains authoritative. This is the main open lead
  for extending geometry backing beyond the plot rules; see [[project-status]].
- `backend_python/rag/` (`chunker.py`, `embedder.py`, `engine.py`, `generator.py`, `ingester.py`,
  `retriever.py`, `store.py`) and `backend_python/query/` (`engine.py`, `planner.py`) implement a
  complete retrieval-augmented query/chat layer over the knowledge model — confirmed built, not a stub,
  and wired to `POST /chat/{job_id}`, `POST /query/{job_id}`, `GET /rag/status/{job_id}` in
  `api/routes.py`. Added after the migration docs were written (git commit `ee0da9c`), so it postdates
  every archived source cited on this page.
- **Chat/RAG-status false "not ingested" after the TTL sweep, fixed 2026-08-03.** `data/jobs/{job_id}/`
  (including `rag_status.json`) is scratch space swept once durable data is captured elsewhere —
  `compliance_report` to Postgres, chunks to Weaviate (see `api/routes.py`'s comment above
  `_JOB_TTL_HOURS`, default 24h, only runs when Postgres persistence is configured). But
  `/rag/status/{job_id}` and `/chat/{job_id}` both gated purely on the local `job_dir`/
  `rag_status.json` existing — once swept, `/rag/status` 404'd (the frontend's poll silently
  swallows the error, per `frontend/src/App.jsx`'s `catch (_) {}`, leaving the UI stuck showing
  its default "not_started" state — "Waiting for pipeline to complete before indexing" — forever)
  and `/chat/{job_id}` 503'd, for a job that was in fact fully ingested and queryable — Weaviate,
  the actual store, was never swept and was never consulted either. (`rag/engine.py`'s `RAGEngine`
  is constructed with a `job_dir` it never uses — `HybridRetriever` only needs `job_id` to filter
  the shared Weaviate collection — so the local-dir requirement was gatekeeping, not a real
  dependency.) Fixed with a new `_rag_readiness()` helper: prefer the fast local status file, and
  only when it's absent fall back to `rag/store.py`'s pre-existing (but previously uncalled)
  `WeaviateStore.count()`, filtered by `job_id`, before concluding a job was never ingested. A
  job with zero chunks anywhere still 404s/503s as before. See `tests/test_api_rag_status.py`.
- **Area-question fix (2026-08-03): RAG ingestion had no correct number to quote for "total buildup
  area" or "floor area."** Traced from a user report that the chatbot's area answers didn't match the
  compliance report. Two independent gaps, both in the ingestion path, not the LLM: (1)
  `rag/chunker.py::_chunk_compliance`'s evidence-detail branch only read `measured`/`required` (mm) and
  `observed_m`/`required_m` (m) — `R-PLOT-COVERAGE`'s evidence (`compliance/plot_engine.py:437-443`)
  carries the absolute `built_up_area_sqm`/`plot_area_sqm` figures (518.64 / 645.00 on the sample) but
  only its `observed_pct` (80.4%) fell into any chunk's text, so the actual square-metre figures were
  never quotable — the pre-existing test for this (`tests/test_rag_chunker.py`) only asserted the
  percentage survived, matching the bug rather than catching it. (2) `design.json` (the flow's
  `DesignModel` — the unit schedule with each unit's own `floor` and `area_sqm`, read from the
  drawing's `AREA=` callouts, and the only source of a genuine per-floor number) was never ingested at
  all: `api/routes.py`'s copy-up step after the flow runs only copied `compliance_report.json/.pdf` and
  `site_geometry.json` from the flow's `compliance/` subdirectory into the job dir the chunker reads
  from, leaving `design.json` behind and structurally invisible to the chat assistant. Both fixed:
  the evidence branch now surfaces `built_up_area_sqm`/`plot_area_sqm`; `design.json` is now copied up
  and read by a new `rag/chunker.py::_chunk_design` producing a `design_summary` chunk (total labelled
  area, summed per floor) and one `unit` chunk per labelled unit, with `design_summary` added to
  `retriever.py`'s always-included chunk types and `generator.py`'s system prompt updated to explain
  that labelled-unit area and geometry-measured coverage are two different quantities that must not be
  conflated, and that per-floor coverage genuinely isn't available when no `design_summary`/`unit`
  chunk covers that floor (should refuse rather than guess). `design.json` also added to
  `api/routes.py`'s `_RAW_ARTIFACTS`/summary-file listings for auditability, matching `site_geometry.json`.
  Suite 264 passed / 1 skipped (up from 243). See `tests/test_rag_chunker.py`'s `TestDesignChunks` and
  `tests/test_api_compliance_flow.py`'s design.json tests.
- **The per-floor number that fix delivered was itself wrong, and so were two of the ten unit areas
  (2026-08-03, later the same day).** The plumbing above was correct; the schedule it carried was not.
  Three defects, all in the "read a fact off neighbouring text" layer, all sharing one shape — a rule
  that always produced an answer where the drawing does not state one. (1) `design/annotations.py`
  inferred a unit's storey as the *lowest floor word anywhere in its owning block*. Aspose groups all
  model-space text under one pseudo-block (`design/dwg_reader.py`'s `MODEL_SPACE`), and the sample's
  model space names ground, mezzanine, first **and** roof — so all ten units, `MEZZANINE-01..04`
  included, came out on the ground floor, and `design_summary` reported "across 1 floor(s)". The
  giveaway is that the floor words pulled in are `MEZZ LVL` / `FIRST FLR LVL` — elevation datums on
  the sections drawn beside the plans, not statements about which storey a unit sits on. Attribution
  now reads **plan titles only** (`_plan_floors_in`), and only when a block titles exactly one
  occupiable plan; a label naming its own storey (`_floor_named_by_label`) overrides that; anything
  else resolves to unspecified with a warning. `_floors_in` deliberately still matches level datums —
  `floors_present` and the `G+M+1` height code are derived from them and would lose the upper storeys
  otherwise. (2) `_nearest` handed each unit label its closest `AREA=` callout with no exclusivity and
  no distance bound. Measured on the sample: 8 callouts for 10 labelled units, so `AREA=50.91SQ.M` was
  claimed by both SHOP-01 (0.9 away) and STORE (12.0 away, no callout of its own), `AREA=19.68SQ.M` by
  both MEZZANINE-03 and STUDIO, one callout by three labels 110 units away in the elevation views, and
  five service-space callouts (`6 SQM`, `9 SQM`) by nobody. `_mutual_nearest` now requires each to be
  the other's nearest, which leaves a unit with no callout unpaired — deliberately unit-free, since an
  absolute cutoff needs a drawing scale `dwg/parser.py` cannot resolve. **`total_unit_area_sqm` was
  377.38 m² and is 306.79 m²**: 70.59 m² of it was one neighbour's area counted twice, and it was on
  the PDF's "Total labelled area" row, not just in the chat. (3) `rag/chunker.py::_chunk_compliance`'s
  `elif` chain read only the *measured* evidence conventions. Most municipal rules aren't measurements
  — they compare a stated requirement against what the drawing shows, as a plain `required`/`observed`
  pair — so **six of the eight findings** reached the retriever as a bare PASSED/FAILED with every
  number stripped (permitted use, height code, corridor width, parking, mezzanine restriction, and the
  certificate's own plot area). The pair is now appended rather than added as another branch, so
  `R-PLOT-COVERAGE` keeps its measured areas *and* its stated requirement, and `_stated()` guards it on
  `is not None` + non-empty so a `0.0` isn't dropped as falsy (the same slip `report/pdf.py` made once).
  `_chunk_design` also now names `floors_present`, because which storeys *exist* is not derivable from
  the unit list — the sample's first floor and roof carry no tenancy labels at all. Verified end to end
  by re-reading the sample DWG and re-querying the live chat index: seven answers that were wrong or
  refused ("the plot area is not specified in the context", from a report stating 645 m² twice) are now
  correct, and `compliance_report.json` is byte-identical — no verdict depended on these fields.
  **Known residual:** `STUDIO` still reads as ground floor. Model space titles only `GROUND FLOOR PLAN`,
  while STUDIO's coordinates put it inside the mezzanine plan's cluster; separating co-located plans
  needs spatial clustering, which is not built. Suite 286 passed / 1 skipped (up from 270).
- **Retrieval accuracy fix (2026-07-28, branch `feature/account-persistence`): aggregate questions were
  silently wrong.** `HybridRetriever.retrieve()` (`rag/retriever.py`) does `collection.query.hybrid(...,
  limit=top_k)` with `top_k=8` — a fixed-size, pure-relevance-ranked window. `chunker.py` also emits a
  handful of precomputed aggregate chunks (`chunk_type="project"`: total rooms across all pages;
  `"page"`: per-page room/entity counts; `"spatial_summary"`: building-wide wall/door/window counts;
  `"compliance_summary"`: pass/fail totals) — but nothing forced those into the top 8. A question like
  "how many doors total" got ranked against dozens of individually-scored per-room chunks, so the one
  chunk with the real cross-building total routinely lost the ranking and never reached the LLM; the
  model then answered from whatever page's rooms happened to be retrieved (observed: correctly reporting
  only page_001's count, or refusing "the context only contains page_001"). Fixed by having `retrieve()`
  run a second `fetch_objects` query (no ranking, just a `chunk_type` filter) for the four summary types
  above and merging them into every response, deduped by text, regardless of hybrid rank. This is a
  query-side fix — it applies retroactively to already-ingested jobs, no re-ingestion needed.
  **Known residual gap:** this only covers fields that already have a precomputed summary chunk; any
  aggregate question without one (e.g. "how many walls total" — no wall-count summary chunk exists) is
  still vulnerable to the same failure mode. For anything where a wrong aggregate answer is
  unacceptable, prefer a structured-query tool call against the source JSON over trusting retrieval
  ranking — not yet built, see [[project-status]] open items.
- **Separately surfaced, and confirmed real on a post-migration job (not stale pre-Aspose data), but
  now itself stale as of the room-detection fix below — see caveat at the end:** a drawing's raw
  classified entity count and its deduplicated opening count answer "how many doors/windows" very
  differently, and window detection looks broken. Checked two jobs: `0f98c27b` (2026-07-21, turned out
  to predate the Aspose migration commit `f56a4b4` by ~30 minutes — not a valid sample of the current
  pipeline) and `33861778` (2026-07-22, confirmed post-migration). On `33861778`: `cad_model.json`'s
  classified `door_count` is **161**, but `building_spatial_model.json`'s deduplicated `openings` array
  (after opening-detection collapses multiple drawn primitives — leaf, swing arc, frame, tag — into one
  physical doorway) has only **7** door openings — a real "symbol count vs. physical-object count" gap,
  not a bug in either number individually. The `spatial_summary` RAG chunk uses the deduplicated count,
  which is the right one to treat as "the answer" for door totals. **Windows look like an actual bug,
  not just a units/counting-convention difference**: `cad_model.json`'s classified `window_count` is
  **0** on this job, even though its own layer table contains `WINDOW`, `A-WIN`, and `WINDOW_TEXT`
  layers — meaning window entities exist in the source DWG but are never being classified as windows at
  all, upstream of opening-detection. Likely culprit: `cad/classifier.py` / `cad/layer_classifier.py`'s
  layer-name matching rules for windows, not `spatial/topology.py`. Not yet investigated further;
  flagged as an open item in [[project-status]].
- **Room-detection undercount fix (2026-07-28, git `a493cbe`, merged to `main`): the deduplicated door
  count above (7 on job `33861778`) predates this fix and should not be trusted as-is.** GitHub issue
  #5 found `detect_rooms()` in `spatial/rooms.py` required an *entire connected component* of the wall
  graph to be degree-2 everywhere (one single closed loop with zero branching) before it would emit any
  room polygons — any T/X-junction where an interior partition wall met another wall, normal in
  essentially any real multi-room floor plan, discarded the whole connected component, not just that
  junction. Only rooms forming a fully isolated, junction-free loop survived (on a real job: 175
  classified ROOM entities → the chat assistant reported 26 rooms). This cascaded downstream because
  `detect_spatial_containment()` only attaches doors/windows to rooms that got a polygon — so doors
  belonging to any undetected room never got a `room_id` and never appeared in per-room data (963
  classified DOOR entities → chat manually summed 58 from the 7 rooms it could see). **Fixed** by
  replacing the whole-component degree-2 check with `shapely.ops.polygonize()` (proper planar-face
  extraction, correct regardless of how many other walls touch a room's junctions);
  `backend_python/tests/test_room_detection.py` added, including a regression test for the exact
  shared-wall T-junction case (old: 0 rooms; new: 2). Separately, `rag/generator.py`'s system prompt now
  explicitly tells the model that `project`/`page`/`spatial_summary`/`compliance_summary` chunks are
  authoritative totals and per-entity chunks are a partial sample, to stop it from re-deriving (and
  under-counting) aggregates it already had. **Practical implication: any job processed before
  2026-07-28 — including `33861778`, cited above — has room/door-attribution data baked in from the old
  buggy algorithm and is not auto-regenerated; the 161-vs-7 door gap and the window-count-0 finding
  above should be re-verified against a job reprocessed after this fix before being treated as current.**
- **Room-detection hardening (commit `30e8717`, 2026-07-28), follow-up to the above:**
  `spatial/graph.py`/`spatial/rooms.py`/`knowledge/builder.py` now carry a per-wall confidence (0.75
  clean layer-name match, 0.35 `geometry_fallback` guess) through to room and page confidence — a room
  bordered by even one fallback-guessed wall reads as lower-confidence than one built entirely from
  clean walls, instead of every room reporting a flat `0.85`/page `0.9`. Standalone ARC entities are now
  tessellated into wall-graph segments (previously only LINE/POLYLINE/LWPOLYLINE were recognized, so a
  curved/rounded wall silently broke its room's boundary closure). `detect_openings()`'s door/window-to-
  wall matching distance is now derived from the drawing's own median wall length rather than a
  hardcoded 500mm, since drawing units are assumed-mm, not verified (see [[architecture]]). Doors/
  windows that can't be matched to any wall within threshold are recorded in a new
  `unmatched_openings` array — surfaced as a pipeline warning and appended as a caveat on the RAG
  `spatial_summary` chunk (`rag/chunker.py`) — instead of silently vanishing from door/window counts.

## 5. API / job lifecycle

`api/main.py` + `routes.py` expose (confirmed by reading `api/routes.py`, 552 lines, 2026-07-21):

| Endpoint | Method | Purpose |
|---|---|---|
| `/upload` | POST | Upload a source file |
| `/process/{job_id}` | POST | Start processing a DWG job |
| `/status/{job_id}` | GET | Job status + ETA |
| `/results/{job_id}` | GET | Final results, artifacts, run manifest |
| `/results/{job_id}/summary` | GET | Cheap dashboard summary (added 2026-07-22, see below) |
| `/results/{job_id}/tab/{tab}` | GET | Lazy per-tab data fetch (added 2026-07-22) |
| `/results/{job_id}/tab/{tab}/download` | GET | Size-guarded raw-artifact download fallback (added 2026-07-22) |
| `/results/{job_id}/raw/{artifact}` | GET | General raw-artifact download, broader artifact-type coverage (added 2026-07-22) |
| `/results/{job_id}/floors` | GET | The run's per-storey slices and each one's files (added 2026-08-05, see §6) |
| `/results/{job_id}/floors/{floor}/{artifact}` | GET | One artifact filtered to one storey, same size guard as the tab routes (added 2026-08-05) |
| `/results/{job_id}/floors/{floor}/{artifact}/download` | GET | The same file as a download (added 2026-08-05) |
| `/events/{job_id}` | GET | Newline-delimited JSON event stream |
| `/rag/status/{job_id}` | GET | RAG ingestion/index status for a job |
| `/chat/{job_id}` | POST | Chat over a job's knowledge model (RAG) |
| `/query/{job_id}` | POST | Structured query over a job's knowledge model |

**All routes now require auth** (added 2026-07-21 on a separate branch, merged 2026-07-22, git `30f3849`
+ `766f3a3`): `api/auth.py` verifies a Supabase JWT via `Depends(get_current_user)` on every route,
including the four new results/tab routes above. Frontend (`apiClient.js`, `AuthForm.jsx`,
`ResetPasswordForm.jsx`, `supabaseClient.js`) gates the whole app behind sign-in/sign-up. **Unverified**:
the actual JWT-verified path — the session that wired auth into the new routes had no `SUPABASE_URL`
configured, so it only confirmed the new routes 401 identically to pre-existing authenticated routes,
not that a real login → authenticated request round-trip works. Verify this before relying on it.

**Fixed 2026-07-22 (git `c67c9d9`, reconciled with a teammate's independent fix in `d8d710f`): two
production bugs only visible once full-scale extraction actually completes.**
- RAG ingestion was permanently failing after the first job — Weaviate's free tier allows only 1
  collection, and `rag/store.py` was creating one per job. Fixed by switching to a single shared
  collection filtered by `job_id` (naming reconciled to a public `COLLECTION_NAME` convention).
  `rag/ingester.py` also gained a two-step `create_collection()` + `delete_job_chunks()` split (kept
  from the teammate's version) instead of one combined step.
- The Data Viewer/dashboard never loaded on large jobs — `/results/{job_id}` inlined multi-GB artifacts
  (`cad_model.json`, etc.) into a single response. Split into the cheap `/summary` endpoint (backed by a
  new `cad_model_summary.json` sidecar so the dashboard never parses the full file) plus lazy per-tab
  `/tab/{tab}` fetches and a size-guarded `/tab/{tab}/download` fallback. The teammate's independent fix
  additionally made `_collect_extracted_info` skip embedding large-artifact content into
  `extracted_info.json` (the actual root cause of that file ballooning to gigabytes; kept as-is) and
  fixed an unrelated Python 3.10 `datetime.UTC` import crash (kept, unmodified).
  Verified end-to-end against a real multi-GB job: `/summary` + `/tab/{tab}` + `/tab/{tab}/download`,
  plus the broader `/raw/{artifact}` endpoint from the teammate's side kept as a general download
  capability (non-conflicting route, covers more artifact types).

`INTEGRATION_GUIDE.md` documents integrating the (now-fallback) `extractor` package directly into a
Flask/FastAPI route, a LangGraph workflow node, batch processing, and DB storage — those examples predate
the DXF-first pivot and describe the extractor package, not the current primary pipeline entry point.
Treat them as a pattern reference for the fallback extractor, not as the current recommended integration
for new work (use the `/process` job API instead).

**Persistence re-scoped from per-user to per-org, and a BCNF violation fixed (2026-07-28, git
`7c2cf85`, GitHub issue #8).** `dwf_jobs`/`dwf_chat_messages` (see [[project-status]] /
[[DWF-Account-Persistence-Scope]]) were user-scoped only until now: `GET /jobs` only showed the
requester's own uploads (invisible to teammates in the same firm), and `POST /chat/{job_id}` had no
ownership check beyond the job existing on disk. PR #6 had already added `api/org.py`'s
`get_current_org` (resolves org via the `memberships` table; auto-picks the org if the user belongs
to exactly one, requires an `X-Org-Id` header if more than one, 403s if none) but nothing used it yet.
`db/migrations/0003_org_scope_dwf_tables.sql` added `org_id` (not null, FK to `organizations`,
backfilled from `memberships`) to `dwf_jobs`, and `api/routes.py` now wires
`Depends(get_current_org)` into `/jobs`, `/upload`, `/results/{job_id}/raw/{artifact}`,
`/chat/{job_id}`, `/chat/{job_id}/history`; `/chat/{job_id}` 403s if the job belongs to a different
org (jobs with no recorded org — i.e. from before this fix — are still let through rather than
locked out). `api/db.py`'s `list_jobs`/`get_compliance_report`/`get_chat_history` now take `org_id`
instead of `user_id`; new `get_job_org(job_id)` authorizes a bare `job_id` against the requester's
org.

Separately, this surfaced a real pre-existing normalization bug, not just a missing feature:
`dwf_chat_messages.user_id` was functionally dependent on `job_id` (every message in a job has the
same owner) while `job_id` was not a key of that table (`id` is — many messages share one `job_id`),
a textbook BCNF violation, directly visible in the data as an identical `user_id` duplicated across
every message row of a job. Fixed by dropping the column; ownership is now derived via a join
through `dwf_jobs.job_id` (both in the updated RLS policy and in `get_chat_history`'s PostgREST
embedded-resource filter `dwf_jobs!inner(org_id)`) rather than stored a second time. Checked the
rest of the schema (`organizations`, `memberships`, the pre-existing org-scoped `jobs` table) for the
same class of violation — none found, all clean single-key-determinant tables. Verified end to end
against the live migrated Supabase data (not just the test suite): `list_jobs`, `get_job_org`,
`get_chat_history` (12 messages round-tripped through the new join), `get_compliance_report` all
confirmed working post-migration; 178 passed / 1 skipped.

**Still separate from the org system's own `jobs` table** — that table has no `filename`/
`compliance_report` columns and there's no unified `chat_messages` table at all, so full
consolidation onto one shared table remains a bigger, not-yet-scheduled cross-team schema change
(see [[DWF-Account-Persistence-Scope]]'s open items).

## 6. Per-storey artifact slices (`floors/`, added 2026-08-05)

Every artifact above covers the whole sheet, so all the storeys are mixed together in each one:
`cad_model.json` holds the ground floor's walls and the first floor's walls in one list and
nothing in the file says which is which. `backend_python/floors/partition.py` writes
`data/jobs/{job_id}/floors/{floor}/` holding the same artifacts filtered to one storey, plus an
`index.json` the API and UI read.

**A floor is a plan-view box.** This deliberately reuses the storeys §0/§4 already identify rather
than deriving a second, disagreeing set: `design/site_geometry.py` finds the plot-boundary copies
(one per drawn storey) while reconciling against the certificate, and `design/depiction.py` names
some of them from the tenancy labels drawn inside. Three consequences worth knowing:

- **It runs after the compliance flow, and only when that flow measured geometry.** No
  `site_geometry.json` means no plan views and therefore no floors; `index.json` then carries
  `available: false` and a reason, which the API passes through as a 200, not a 404 — "this run
  has no plan views" is an ordinary outcome the UI has to explain.
- **Storey names come from `design.json`, not `site_geometry.json`.** The two disagree by
  construction: site geometry is written in `measure_site_node`, *before* `apply_depiction` runs
  the elimination step that names the last unnamed storey. On the sample that step is the only
  thing that identifies the first floor (it carries no tenancy label of its own), so reading site
  geometry alone buries a real storey — 7,474 semantic entities on the sample — in a `view-NN`
  bucket.
- **A plan view nothing named is kept as `view-NN`, and everything outside every view goes to
  `unassigned`.** The unassigned bucket is not a leftover bin: it holds the elevation and section
  linework, the title block, and every `cad_model.json` text label, since those are all positioned
  at `[0, 0]` (the known upstream gap noted in §4). A count that looks short on every floor is
  usually accounted for there.

The slices are a **partition**: floors plus `unassigned` add back up to the whole artifact, each
item appears exactly once, and nothing is recomputed — a figure that is wrong on a floor is wrong
upstream. Attribution is one representative point per item (insertion point, bounding-box centre,
midpoint) tested for containment, with two guards that matter: an item larger than the view box in
*both* axes is not attributed to it (a sheet border drawn around every view has its centre inside
one of them), and a bare position of exactly `[0, 0]` is read as "no position recorded" rather than
a coordinate, since that is what both artifacts emit when they have none.

Two supporting additions upstream, both purely additive to the artifacts: `DepictionAnalysis` now
serializes `view_boxes`/`duplicate_views` (the boxes every `per_view` index refers to — they cannot
be re-derived without the certificate reconciliation), and `SiteGeometry` gained `plan_views`,
which joins each box to its plot/footprint entity ids, built-up area, clearances and storey name.
That join previously did not exist anywhere: `view_clearances_m` is ordered by plot entity id and
`view_boxes` left to right, so anything pairing them by position would silently attribute one
storey's setback to another. `view_clearances_m` itself is unchanged, so no verdict moved.

Measured on job `audit1` (8 plan views, 3 named): 9 entries, 1.4 s, ~90 MB of slices against
~108 MB of source artifacts, and the mezzanine's 3 KITCHEN labels reconcile against
`dwellings_by_floor.mezzanine == 3` with `R-PLOT-MEZZ-USE` appearing on that storey and no other.
Served by `GET /results/{job_id}/floors[/{floor}/{artifact}[/download]]` and rendered by
`frontend/src/components/FloorExplorer.jsx` on the dashboard and in Documents → a past scan.

## Reproducibility tooling

`process_dwg.py` has its own local `_write_run_manifest()` (writes `run_manifest.json`: per-artifact
SHA256 hashes, runtime settings, entity counts) — this is what's actually live, not
`pipeline/determinism.py`'s `RunManifest` class. **Correction (2026-07-21):** `pipeline/determinism.py`
(`RunManifest`, `write_manifest`) and `pipeline/compare.py` are standalone/unused tooling — confirmed
zero live imports anywhere in the codebase outside their own module. `pipeline/processor.py`, the
CloudConvert-based orchestrator these apparently belonged to, was deleted 2026-07-21 as dead code;
`determinism.py`/`compare.py` were left in place (self-contained, no import cascade risk) but are not
part of the live pipeline. Determinism was verified directly for the new DWG pipeline instead: running
`process_dwg()` twice against the same input and diffing every output file byte-for-byte (excluding
timestamp/absolute-path/timing fields) showed no differences.
