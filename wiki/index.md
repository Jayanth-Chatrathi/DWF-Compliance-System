---
tags: [index]
sources: []
---

# Wiki index

Synthesized project knowledge base for DWF-Compliance-System. Start here each session.

**Latest, as of 2026-08-05: a job's artifacts can now be read one storey at a time.** Every
artifact the pipeline writes covers the whole sheet, so `cad_model.json` holds every floor's walls
in one list with nothing saying which is which — any wrong count had to be investigated against the
whole drawing. `backend_python/floors/` slices them into `data/jobs/{job_id}/floors/{floor}/`, one
directory per drawn storey, reusing the plan views `site_geometry`/`depiction` already find rather
than deriving a second set; a new **Floor Breakdown** section in the UI picks a storey and lists
its files. The slices are a partition — floors plus an `unassigned` bucket add back up to the whole
artifact — and nothing in them is recomputed, so a figure that is wrong on a floor is wrong
upstream. Two findings from building it: storey names have to come from `design.json`, since
`site_geometry.json` is written before the elimination step that names the last storey (on the
sample that is the first floor, 7,474 entities), and `SiteGeometry` gained `plan_views` because the
box↔clearances join it performs did not exist anywhere — the two lists are ordered differently, so
pairing them by position attributes one storey's setback to another. Existing jobs are **not**
backfilled: floors are written for new uploads only. Suite **499 passed / 1 skipped**. See
[[pipeline]] §6 and `wiki/log.md`.

**Latest, as of 2026-08-04: every CLI run was parsing the drawing in Aspose.CAD's evaluation mode,
and the cross-view label dedup that blocked half a dozen answers now works.** `.env` was read by a
private helper inside `api/main.py`, so only the API server saw `ASPOSE_CAD_LICENSE_PATH`; evaluation
mode does not fail, it silently returns a fraction of the drawing (**2,175 entities against 27,971**
on the sample), and at that density no plot boundary reconciles, so `build_site_geometry` returns
`None` and setback/coverage/encroachment all degrade to the annotation-only fallback while the run
reports success. The loader now lives in `envvars.load_dotenv`, the CLIs call it, and an unlicensed
parse says so. Separately, `design/depiction.py` (new) resolves label occurrences into physical
counts by reusing the plot copies `site_geometry` already finds — one per drawn storey — so a label
inside a plan belongs to that storey, one outside every plan is elevation/section depiction, and one
appearing once per storey at the same offset is a single vertical element. All four of the sample's
ground-truth counts come out exactly: **16 BATH → 13 bathrooms, 12 KITCHEN → 10 dwellings (1/3/6),
5 LIFT → 1 lift, 5 shop labels → 4 shops.** Also fixed: `page_entity_count` (always 0 → 20,620); the
plot number, which frequency-ranking put *last* because parcel labels are drawn once per boundary
edge (elected neighbour 9901 over subject 9903 — now title block provisional, certificate
authoritative, and `design.json` rewritten after reconciliation); encroachment separated from zero
clearance (**38.39 m² outside the plot** was reported as "built hard against the boundary"); the
layer-rule ordering (`HATCH (WALL)` → WALL, `A-DOR` and `A-Furniture` → nothing); the retriever's
unbounded always-include fetch; and superlative answers taken from the retrieved sample. Suite
**436 passed / 1 skipped**. See [[pipeline]] §4 and `wiki/log.md`.

**As of 2026-08-03: the unit schedule the chat assistant and the PDF both quote was wrong
in three independent ways, and all three were rules that answered where the drawing states
nothing.** Every unit was attributed to the ground floor (storey was read as the lowest floor word
in the owning block, and Aspose puts all model-space text in one block — so the sample's sections
contributed `MEZZ LVL`/`FIRST FLR LVL` and outvoted the plans); two of ten units carried a
neighbour's area (8 `AREA=` callouts for 10 labelled units, assigned by nearest label with no
exclusivity), making **`total_unit_area_sqm` 377.38 m² where it should be 306.79 m²**; and six of
the eight compliance findings reached the retriever with every number stripped, because
`_chunk_compliance` read only the *measured* evidence conventions and most municipal rules state a
plain `required`/`observed` pair. Fixed by rules that can decline: plan-titles-only attribution,
mutual-nearest area pairing, and an appended `required`/`observed` clause. Verified against the
sample DWG and the live chat index — seven previously wrong or refused answers are now correct
("the plot area is not specified in the context" → plot 9903, 645 m²), and
`compliance_report.json` is byte-identical, since no verdict depended on these fields. Suite **286
passed / 1 skipped**. Three related bugs found in the same pass were reported but not fixed at the
time — `page_entity_count` always 0, `detect_openings` doing no deduplication (813 doors for ten
units), and the retriever's unbounded always-include fetch omitting `unit`. All three are fixed as
of 2026-08-04; see the banner above. See [[pipeline]] §4 and `wiki/log.md`.

**Latest, as of 2026-07-29 (branch `feature/geometry-backed-compliance`): the compliance report uses
the extraction pipeline's geometry for the first time, and the sample plot's setback rule flips from
PASSED to FAILED as a result.** Until now *none* of `process_dwg.py`'s output reached the report —
the LangGraph flow re-read the DWG from scratch and every finding came from text annotations plus
certificate OCR, while `relation_graph.json` and the knowledge/spatial models were read by nothing
but a download button. A new `measure_site` node (`design/site_geometry.py`) reads `dxf_semantic.json`
out of the extraction job dir, finds the plot boundary and the building outline, and reconciles the
plot against the certificate's own stated area/dimensions before trusting it. `R-PLOT-SETBACK` and
`R-PLOT-COVERAGE` are now measured at 0.85 confidence, and a new 8th rule
`R-PLOT-AREA-CORROBORATION` cross-checks drawing against certificate (which matters because a DWG
embeds the *neighbours'* certificates too, so OCR can pair the wrong one). **The substantive change:
the 24 SETBACK callouts are modally 3 m and the old rule passed, but the measured clear distances to
the four plot edges are 3.000 / 0.000 / 0.000 / 1.930 m against a required 3.0 m — a callout states a
design dimension, not the minimum clear setback.** Coverage went from `NOT_APPLICABLE` to a measured
518.64 m² of 645.00 m² (80.4%). Every rule falls back to the previous annotation-derived behaviour
when the geometry is absent or cannot be reconciled, so the report degrades in confidence, not
correctness. **Two upstream blockers were measured, not assumed, and stop this going further:**
`compliance/engine.py`'s egress rules must stay disabled (501 evaluations / 255 FAILED on a real job,
essentially all artifacts of door *symbol* primitives and empty room→door attribution), and room
labels cannot be joined to room geometry at all (all 2,748 `cad_model.json` text positions are
`[0,0]`, `entity_registry.json` has no text, and zero of 13 tenancy labels fall inside any of the 102
detected room polygons). Suite **243 passed / 1 skipped**, up from 179. See [[pipeline]] §0 and §4,
and [[project-status]] for the dependency order for going further.

**Also 2026-07-29: a wasted-work audit found `cad_model.json` was 2.8 GB, 2.1 GB of it one wrong
array, and cut the extraction pipeline from 137 s to 28 s.** `topology.wall_relationships` held
12,382,776 entries — exactly C(4977,2), every wall paired with every other, all recorded
`"connected"` — because `cad/topology.py` read `w["geometry"]["start"]` while `Wall.to_dict()` emits
`start` at the top level, collapsing every wall onto the origin. A second bug sat underneath it
(wall points are 3D, `bounds_from_point` unpacks two ordinates), so opening detection had never run
at all; the test fixture masked both by emitting *two* dict shapes, one of which nothing produces.
Both fixed, plus RAG ingestion parsing all 2,831 MB of `cad_model.json` to use 0.63 MB of it — now
served from a ~10 KB digest. Measured: artifacts **3,082 MB → 301 MB**, and topology now reports
real values (87,666 connected / 16,697 parallel / 22,601 perpendicular / 2,511 openings) with the
compliance output unchanged. Known dead weight deliberately left, with reasons: `relation_graph.json`
(191 MB, no reader), `spatial_debug.json` (holds the only copy of the room polygons — fold it in,
don't delete), `knowledge_graph.json` (duplicate). See [[pipeline]] §3.

**As of 2026-07-28 (git `7c2cf85`, GitHub issue #8): account persistence is now org-scoped,
not user-scoped, and a real BCNF violation got fixed along the way.** `dwf_jobs`/`dwf_chat_messages`
previously only ever scoped data to the uploading `user_id` — a teammate's scan was invisible to
anyone else at the same firm, and `POST /chat/{job_id}` had no ownership check at all. PR #6's
`api/org.py` (`get_current_org`, resolves org via `memberships`) is now wired into the routes that
touch Postgres persistence, backed by `db/migrations/0003_org_scope_dwf_tables.sql` (adds `org_id`
to `dwf_jobs`, backfilled from `memberships`). Auditing the whole persistence schema for BCNF
compliance (as requested) turned up a genuine violation: `dwf_chat_messages.user_id` was
functionally dependent on `job_id` — every message in a job has the same owner — but `job_id` wasn't
a key of that table, so the same `user_id` was silently duplicated across every message row of a
job. Fixed by dropping the column; ownership is now derived via a join through `dwf_jobs.job_id`
instead of stored twice. Verified end to end against the live migrated Supabase data. See
[[pipeline]] (bottom of section 5) and [[project-status]] for detail.

**Also as of 2026-07-28: the last CloudConvert dependency is gone — the system is DWG-only end
to end.** The 2026-07-21 rewrite below converted the `/upload` orchestrator (`process_dwg.py`) to
Aspose.CAD but left the **compliance flow** (`backend_python/flow/`, the LangGraph pipeline behind
`run_flow.py` that renders the PDF report) still calling CloudConvert to make a DXF and to emit the
certificate rasters — the root `CLAUDE.md` and `wiki/index.md` contradicted each other on this
point, and the code showed the flow was the one still converting. It now reads everything from the
one DWG: design annotations *and dimensions* via Aspose (`design/dwg_reader.py`), municipal
certificates out of the drawing's embedded OLE objects (`dwg/ole_rasters.py`, reading
`CadOle2Frame.binary_data` — no native binary needed), OCR via Gemini `gemini-3.1-flash-lite`. `backend_python/conversion/` and `design/dxf_reader.py` are
deleted, as are the now-unreachable `dwfx/` and `extractor/` DWF readers and the W2D-era ad-hoc
scripts. Suite is **174 passed / 1 skipped**. See [[pipeline]] §0 for the three non-obvious things
DWG-only input changed (dimension measurements are stored apart from their labels; only *placed*
geometry counts, since the sample defines 4,012 blocks but places 188; and a DWG embeds the
neighbouring plots' certificates too) and [[architecture]]'s top note for the component picture.
Settings were also renamed `DWF_*` -> `DWG_*`; `backend_python/envvars.getenv` keeps the old names
working with a deprecation warning, and `process_dwf.py` was renamed `process_dwg.py`. The flow is
now **wired into `/upload`** (it was CLI-only, so the app produced no report at all — see the
2026-07-28 `lint | Compliance report was never reaching the app` entry in `wiki/log.md`). This
supersedes the "DWG-first via Aspose.CAD, no CloudConvert/DXF conversion step" claim two banners
down — that was only ever true for `process_dwg.py`, not the compliance flow, until now.

**Also as of 2026-07-28 (git `a493cbe`, merged to `main`): room detection was undercounting
rooms by ~7x, and the RAG chat inherited the error.** GitHub issue #5 (filed by a teammate, Nav
Yadav) reported that on a real job with 175 classified ROOM entities and 963 classified DOOR
entities, the chat assistant reported only 26 rooms, and manually summed doors from the 7 rooms it
had visibility into (58) instead of quoting the real total. Two independent root causes, both
fixed in the same commit: (1) `backend_python/spatial/rooms.py::detect_rooms()` required an
*entire connected component* of the wall graph to be degree-2 everywhere (one clean closed loop) —
any T/X-junction where an interior partition wall met another wall (normal in essentially any
real multi-room floor plan) discarded the whole component, not just that junction, so only fully
isolated single-loop rooms survived. Fixed by switching to `shapely.ops.polygonize()` for proper
planar-face extraction; `shapely>=2.0` added to `requirements.txt`. (2) `rag/generator.py`'s system
prompt never told the model that `project`/`page`/`spatial_summary`/`compliance_summary` chunks are
authoritative project-wide totals and per-entity chunks are a non-exhaustive sample — so even with
the correct aggregate already force-included in context (see the 2026-07-28 retrieval fix below),
the model would still show its work by manually summing a handful of rooms instead of quoting the
number it had. New regression test `backend_python/tests/test_room_detection.py` covers the exact
shared-wall T-junction case (old code: 0 rooms detected; new code: 2). **Important caveat for
anyone using previously-processed jobs, including job `33861778` cited elsewhere on this page and
in [[pipeline]]/[[project-status]]: jobs processed before this fix (commit `a493cbe`, 2026-07-28)
have `building_spatial_model.json`/`building_knowledge_model.json` baked with the old undercounted
room data and are not auto-regenerated — any room-count-dependent number from before this date
should be treated as stale until that job is reprocessed.** See [[pipeline]] section 4 and
[[project-status]] for detail.

**Also as of 2026-07-28 (branch `feature/account-persistence`, merged to `main`):** two
things landed this session, both on top of the DWG/Aspose pipeline described below (untouched by
either): (1) **account-wide Postgres persistence** — a `dwf_jobs`/`dwf_chat_messages` schema in the
team's shared Supabase project plus `api/db.py`, so compliance reports and chat history survive backend
restarts/redeploys/different machines instead of living only in `data/jobs/{job_id}/` and browser
state; raw pipeline artifacts stay as local scratch files with a TTL sweep. (2) **RAG retriever
accuracy fix** — hybrid top-k search was silently dropping precomputed aggregate/summary chunks
(project/page/spatial/compliance totals) in favor of individually-ranked entity chunks, so questions
like "how many doors total" answered from whatever page's chunks happened to rank highest instead of
the real building-wide count; fixed by always including summary-type chunks regardless of hybrid rank.
Also surfaced, not yet fixed, and confirmed on a genuinely post-migration job (not stale pre-Aspose
data — first checked job predated the Aspose commit by ~30 minutes and was re-verified against a real
2026-07-22 run): classified CAD entity counts and deduplicated opening-detection counts disagree a lot
(161 classified door entities vs. 7 detected door openings on one real job) because they count
different things (symbols vs. physical openings, not a bug) — but window classification looks like a
genuine bug: `window_count: 0` in `cad_model.json` on a drawing whose own layer table has `WINDOW`/
`A-WIN`/`WINDOW_TEXT` layers, meaning windows are never being classified at all, likely in
`cad/classifier.py`/`cad/layer_classifier.py` rather than the opening-detection stage. See
[[project-status]] for detail and the still-open items. **Also corrects a
staleness gap**: [[project-status]]'s "Verified directly against code" section still described the
pre-DWG-migration (CloudConvert/DXF) architecture as current, three lint passes after the DWG/Aspose
migration below made that inaccurate — flagged and corrected in this pass, see [[project-status]].

**As of 2026-07-22 (git `766f3a3`, merged to `main`):** three things landed since the DWG rewrite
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
(`README.md`, `SETUP.md`, `CONTRIBUTING.md`) were not updated for *this* rewrite and described the
old CloudConvert/DXF architecture until 2026-07-28, when they were rewritten — they are accurate
again now. `backend_python/conversion/` (CloudConvert client) and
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

- [[architecture]] — What the system does end to end (DWG → CAD model → compliance report), major
  components (`api/`, `backend_python/*` subpackages, `frontend/`), and the repo layout.
- [[pipeline]] — Deeper detail on each stage: §0 the compliance-PDF flow (`flow/`), then DWG
  ingestion, normalization, relation detection, CAD/knowledge modeling, compliance evaluation, the
  job/API lifecycle, and determinism tooling.
- [[known-issues-history]] — Consolidated timeline of the old W2D binary-parser era: what broke (94%
  UNKNOWN entities, garbage coordinates from brute-force decoding), what was "fixed" (5 coordinated
  fixes), and where docs overstated completion vs. what was actually validated, ending in the 2026-07-13
  migration to the current DXF-first pipeline.
- [[project-status]] — Current state per the most recent archived docs (the 2026-07-13 migration +
  cleanup reports), what's confirmed done, and what has no archived documentation at all (must be
  checked against live code).

## Raw sources (ingested, then deleted 2026-07-21)

Root guides (live, user-facing, and maintained — rewritten 2026-07-28 for the DWG-only architecture):
- `README.md` — project overview, quick start, API endpoints, job artifacts, determinism/spatial-index
  config.
- `SETUP.md` — install/config instructions for backend + frontend, deterministic testing commands.
- `CONTRIBUTING.md` — dev workflow, determinism-validation requirement for relation-engine PRs (skimmed,
  not a full ingest target but referenced for the determinism/testing convention).

`docs/archived/*.md` (25 files, historical dev artifacts from the old W2D-era pipeline and its
migration) were fully ingested into this wiki and then **deleted on 2026-07-21** along with other
confirmed-dead material (`GITHUB_PREP.md`, root `output/`, `dwf_extractor_cpp/`,
`backend_python/fallback/w2d/`, `backend/`) — see `wiki/log.md` for the deletion entry and
`wiki/known-issues-history.md` for what those files documented. Do not assume any of these paths
still exist; the content that mattered is preserved here.

See `wiki/log.md` for the ingest log.
