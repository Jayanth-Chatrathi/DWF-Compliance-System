---
tags: [status, migration]
sources: [docs/archived/PROJECT_MIGRATION_REPORT.md, docs/archived/MIGRATION_CLEANUP_REPORT.md, README.md, SETUP.md, CONTRIBUTING.md]
---

# Project status

> **Stale-claim correction (2026-07-28 lint pass):** the "Verified directly against code (2026-07-21)"
> section immediately below was never updated for the DWG/Aspose migration (git `f56a4b4`, also
> 2026-07-21, but a few hours *after* this section was written) — it still describes the CloudConvert/
> DXF pipeline (`process_dwf()`, "DXF-first pipeline is real") as current and cites a 2-failed test
> count. Both are wrong as of today: the live pipeline is DWG-first via `AsposeDwgParser`
> (`process_dwg()`, see [[architecture]] and [[pipeline]] section 1 — this was correctly documented in
> those two pages and in `wiki/log.md`'s 2026-07-21 DWG-migration entry, just never back-ported to this
> page), and `python -m pytest tests -q` from `backend_python/` gives **160 passed, 0 failed** today
> (re-run 2026-07-28) — the CloudConvert-mock tests that were failing got deleted along with
> `conversion/`, not fixed. See "Verified directly against code (2026-07-28)" further down for what's
> actually current; the section immediately below is kept for history only, not as current status.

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
- **DXF-first pipeline is real, not just documented intent**: `backend_python/process_dwg.py` (548
  lines, `process_dwg()` orchestrator) and `backend_python/pipeline/processor.py`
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
- **`backend_python/entity_store/`**: implemented (~248 lines), used by `process_dwg.py` to build the
  entity registry.
- **`fallback/w2d/`**: confirmed genuinely dead code. Repo-wide grep for `fallback.w2d` / `fallback/w2d`
  imports outside the package itself returns nothing — nothing in `api/`, `backend_python/process_dwg.py`,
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

## Verified directly against code (2026-07-29)

- **A wasted-work audit found `cad_model.json` was 2.8 GB of which 2.1 GB was one wrong array,
  and halved the pipeline by fixing it.** `topology.wall_relationships` held 12,382,776 entries —
  exactly C(4977,2), the complete pairwise matrix of every wall — all saying `"connected"`, because
  `cad/topology.py` read `w["geometry"]["start"]` while `Wall.to_dict()` emits `start` at the top
  level, collapsing every wall onto the origin. A second bug was hidden underneath it (wall points
  are 3D; `bounds_from_point` unpacks two ordinates), so opening detection had never run. Both
  fixed; the test fixture that masked it — it emitted *both* dict shapes — now emits only the one
  production produces. Separately, RAG ingestion was parsing all 2,831 MB of `cad_model.json` to
  use 0.63 MB of it, now served from a ~10 KB digest in `cad_model_summary.json`. Measured on job
  `c2d1b079`: artifacts **3,082 MB → 301 MB**, `process_dwg` **137.4 s → 28.3 s**, topology now
  reporting real values (87,666 connected / 16,697 parallel / 22,601 perpendicular / 2,511
  openings), compliance output unchanged. Suite **243 passed / 1 skipped**. See [[pipeline]] §3.
- **Known remaining dead weight, deliberately left:** `relation_graph.json` (191 MB, 783,379 edges,
  15.4 s) has no reader but the download button; `spatial_debug.json` (5.7 MB) has no reader and no
  download route, but holds the only copy of the room polygon coordinates — fold it into
  `building_spatial_model.json` rather than deleting it, since the room-labelling work below needs
  it; `knowledge_graph.json` duplicates a block already inside `building_knowledge_model.json`; and
  `evidence_records`/`line_groups`/`room_candidates` in `cad_model.json` have no readers.

- **The compliance report now uses the extraction pipeline's geometry — for the plot rules only**
  (branch `feature/geometry-backed-compliance`). Until this change *none* of `process_dwg.py`'s
  output reached the report: the flow re-read the DWG and every finding came from text annotations
  plus certificate OCR, while `relation_graph.json` and friends were read by nothing but a download
  button. `flow/`'s new `measure_site` node (`design/site_geometry.py`) reads `dxf_semantic.json`
  from the extraction job dir and measures the plot boundary and building outline; `plot_engine.py`'s
  setback and coverage rules are now measured at 0.85 confidence, and a new 8th rule
  `R-PLOT-AREA-CORROBORATION` cross-checks drawing geometry against the certificate. **The
  substantive finding: on the sample submission this flips the setback rule from PASSED to FAILED.**
  The 24 SETBACK callouts are modally 3 m, but the measured clear distances to the four plot edges
  are 3.000 / 0.000 / 0.000 / 1.930 m against a required 3.0 m side/rear — and that conclusion holds
  under every possible road-frontage assignment, since only one edge can be exempt. Coverage went
  from `NOT_APPLICABLE` to a measured 518.64 m² of 645.00 m² (80.4%). Test suite **231 passed / 1
  skipped** (up from 179; `tests/test_site_geometry.py`, `tests/test_plot_engine.py` and
  `tests/test_rag_chunker_compliance.py` are new).
  See [[pipeline]] §0 and §4.
- **Two upstream data-quality blockers, measured rather than assumed, that stop geometry backing
  going any further right now.** (1) *Egress rules must stay disabled.* Running the existing
  `compliance/engine.py` against a real job's knowledge model yields 501 evaluations with **255
  FAILED**, essentially all spurious: DOOR entities are ~50–77 mm primitives of door *symbols* rather
  than openings (963 of them for a couple of dozen real doors), room→door attribution is empty (1515
  of 2339 openings matched no wall), accessibility "passes" are the vacuous `99999.0` sentinel, and
  corridor width is N/A because rooms have no labels. (2) *Room labels cannot be joined to room
  geometry.* `cad_model.json`'s 2,748 text labels all have `position: [0, 0]` (a real bug — the same
  entities have correct coordinates in `dxf_semantic.json`) and `entity_registry.json` holds no text
  at all; and even with positions, point-in-polygon of all 13 tenancy labels against all 102 room
  polygons gives zero hits, because the polygonizer finds slivers and toilet-sized faces rather than
  the 50–57 m² shops. Fixing opening detection and room labelling upstream is the prerequisite for
  geometry-backing anything beyond the plot rules. Detail in [[pipeline]] §4.

## Verified directly against code (2026-07-28)

- **Pipeline is DWG-first via Aspose.CAD, not DXF-first** — `process_dwf.py`'s `process_dwg()`
  orchestrator, `dwg/parser.py`'s `AsposeDwgParser`. No CloudConvert/DXF conversion step; `dxf/` is kept
  only as a secondary/legacy path, not in the live upload→process flow. See [[architecture]] and
  [[pipeline]] section 1 for full detail — this was accurate elsewhere in the wiki already, just not
  reflected on this page until now.
- **Test suite**: 164 passed, 0 failed (`.venv/Scripts/python -m pytest -q` from `backend_python/`,
  re-run 2026-07-28 after the room-detection hardening commit below — up from the 160 reported in
  `wiki/log.md`'s 2026-07-21 DWG-migration entry; the 2 previously-known `test_cloudconvert.py` mock
  failures no longer reproduce). **Note:** run via the repo-root `.venv`, not system Python — system
  Python lacks `shapely`, which `spatial/rooms.py` imports, and fails to even collect the spatial tests.
- **Account-wide Postgres persistence** (branch `feature/account-persistence`, **merged to `main`
  2026-07-28**): `dwf_jobs`/`dwf_chat_messages` tables in the team's shared Supabase project, written via
  `api/db.py` (service-role key, bypasses RLS). Only `compliance_report.json` is durably persisted per
  job; raw pipeline artifacts remain local scratch files under a TTL sweep. Chat turns persist
  per-message. See [[pipeline]] section 5 and [[architecture]]'s "Account-wide persistence" note.
- **Persistence re-scoped from user to org, and a BCNF violation fixed (2026-07-28, git `7c2cf85`,
  GitHub issue #8)**: the persistence above was user-scoped only until this fix — a teammate's scan
  was invisible to anyone else in the same org, and `/chat/{job_id}` had no ownership check at all.
  `db/migrations/0003_org_scope_dwf_tables.sql` added `org_id` to `dwf_jobs` (backfilled from
  `memberships`), and `api/routes.py` now wires PR #6's `get_current_org` into every route that
  touches persistence. A full-schema BCNF audit (requested explicitly, not just the new column) found
  `dwf_chat_messages.user_id` was a genuine violation — functionally dependent on `job_id`, which
  wasn't a key of that table — duplicated identically across every message in a job; fixed by
  dropping the column and deriving ownership via a join through `dwf_jobs.job_id` instead. Verified
  live against the migrated Supabase data (not just tests): `list_jobs`, `get_job_org`,
  `get_chat_history`, `get_compliance_report` all confirmed working. `organizations`, `memberships`,
  and the pre-existing org-scoped `jobs` table were checked too — no violations found there. See
  [[pipeline]] (end of section 5) for the full writeup.
- **RAG retrieval fixed for aggregate questions with a precomputed summary chunk** (project/page/
  spatial/compliance totals) — see [[pipeline]] section 4's retrieval-accuracy-fix note. **Still open**:
  no fix yet for aggregate questions without a precomputed summary chunk (e.g. total wall count) — those
  remain vulnerable to the same failure mode retrieval ranking previously caused for doors/rooms.
- **Room-detection undercount fixed (2026-07-28, git `a493cbe`, merged to `main`) — GitHub issue #5**:
  `spatial/rooms.py::detect_rooms()` discarded an entire wall-graph connected component the moment any
  node in it had degree 3+ (a T/X-junction, normal wherever two interior walls meet) instead of just
  skipping that junction, so only fully isolated single-loop rooms were ever detected — a real job with
  175 classified ROOM entities was reported as 26 rooms by chat, and doors belonging to undetected rooms
  never got attached to any room (963 classified DOOR entities → chat manually summed only 58 from the 7
  rooms it could see). Fixed via `shapely.ops.polygonize()` planar-face extraction; regression test
  added (`backend_python/tests/test_room_detection.py`). Separately, `rag/generator.py`'s system prompt
  now tells the model to prefer precomputed summary-chunk totals over manually summing a partial sample
  of per-entity chunks — a second, independent contributor to the same wrong-total symptom. See
  [[pipeline]] section 4 for the full writeup.
- **Open data-quality bug, not yet investigated, and evidence now stale — needs re-verification on a
  post-2026-07-28 job**: window classification returns `window_count: 0` in `cad_model.json` on job
  `33861778` (2026-07-22) despite the source DWG having `WINDOW`/`A-WIN`/`WINDOW_TEXT` layers — windows
  appear to never be classified at all, independent of the RAG fix above. Likely in `cad/classifier.py`
  or `cad/layer_classifier.py`. Doors on that same job showed a large gap between classified entity
  count and deduplicated opening count (161 vs. 7) — plausibly a real symbol-vs-physical-object gap as
  originally assessed, but `33861778` was processed **before** the room-detection fix above, and door
  attribution as well as opening counts flow through the same `spatial/` pipeline that fix touched, so
  neither number on this job should be trusted as current until it's reprocessed.
- **Room-detection hardening merged to `main`** (commit `30e8717`, 2026-07-28), follow-up to the fix
  above: per-wall/room/page confidence scoring replaces flat constants, ARC walls are now recognized in
  wall-graph construction, the door/window-to-wall matching threshold is adaptive (drawing's own median
  wall length) instead of a hardcoded 500mm, and unmatched doors/windows are recorded instead of
  silently dropped. See [[pipeline]] section 4 for detail. Directly relevant to the window-
  classification bug above: this fix surfaces *unmatched* openings but does not address entities that
  are never classified as windows in the first place (`cad/classifier.py`) — that root cause is still
  open.
- **Global cross-job chat** ([[DWF-Global-Chat-Scope]] in the Obsidian vault) is still scoped-only, not
  built — persistence landing this session (`dwf_jobs` in Postgres) is relevant future infrastructure
  for it but wasn't built with that in mind.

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

**Highest-value open lead (as of 2026-07-29):** the two upstream data-quality blockers above are what
gate extending geometry backing past the plot rules. In rough dependency order: (1) restore text
positions in `cad_model.json` / carry TEXT into `entity_registry.json` — the coordinates already exist
in `dxf_semantic.json`, so this is plumbing, not analysis; (2) make `spatial/rooms.py` find the actual
tenancies rather than wall-cavity slivers, which unblocks labelling rooms by containment and therefore
room/unit counts, per-room areas checkable against the `AREA=` callouts, and corridor identification;
(3) collapse door *symbol* primitives into physical openings so door widths mean something — only then
is re-enabling `compliance/engine.py`'s egress rules worth doing. Do not re-enable it before (3): it
is currently measured to produce 255 false failures on a real job.

See also: [[architecture]], [[pipeline]], [[known-issues-history]].
