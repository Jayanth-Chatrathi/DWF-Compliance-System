# Wiki log

## [2026-08-04] ingest | Cleared the open extraction/RAG backlog; found the CLI parses unlicensed

Worked through the remaining items from the 2026-08-03 audit (`page_entity_count`, the plot-number
heuristic, encroachment vs zero clearance, the layer-rule ordering, the retriever's unbounded
always-include fetch, extremum answers, the spatial/CAD wall disagreement, and cross-view label
dedup). Read `knowledge/builder.py`, `design/annotations.py`, `design/site_geometry.py`,
`cad/layer_classifier.py`, `spatial/graph.py`, `rag/{chunker,retriever,generator}.py`,
`compliance/plot_engine.py` and `flow/nodes.py`, and measured every claim against job `a8b4d1b8`'s
artifacts and a full pipeline run rather than against the audit's numbers.

**The largest finding was not on the list.** `.env` was read by a private `_load_dotenv` inside
`api/main.py`, so only the API server ever saw it. Every CLI entry point therefore ran without
`ASPOSE_CAD_LICENSE_PATH`, and Aspose.CAD in evaluation mode does not fail — it silently returns a
fraction of the drawing. The sample DWG parses to **2,175 entities unlicensed against 27,971
licensed**, and at that density no plot boundary reconciles, so `build_site_geometry` returns
`None` and every geometry-measured finding (setback, coverage, encroachment, and the new view
segmentation) quietly degrades to the annotation-only fallback while the run still reports success.
Moved the loader to `envvars.load_dotenv`, called it from `run_flow.py` and `process_dwg.py` as well
as the API, and made an unlicensed parse say so in `result.warnings` instead of looking like a
sparse drawing. This was pre-existing on `main` — verified by parsing with the committed
`dwg/parser.py`, which truncates identically.

**Cross-view depiction dedup now works** (`design/depiction.py`, new). The sheet draws each storey
over its own copy of the plot boundary, and `site_geometry` already finds those copies while
reconciling against the certificate — so the storey plans are spatially separable for free. A label
inside a plan belongs to that storey; a label outside every plan is elevation/section linework and
never an extra object; a label appearing once per storey at the same offset is one vertical element.
Against the sheet's own ground truth all four counts come out exactly: **16 BATH labels → 13
bathrooms (2/4/7, seven on the first floor), 12 KITCHEN → 10 dwellings (1/3/6), 5 LIFT → 1 lift,
5 shop labels → 4 shops.** The first floor carries no tenancy label at all, so its plan is named by
elimination once the other occupiable storeys are identified from `SHOP-`/`MEZZANINE-` labels.

Also: the plot number is no longer elected by frequency — parcel labels are drawn once per boundary
edge, so counting them elected the neighbour with the most shared boundary (**9901**, 8 labels) over
the subject (**9903**, 1), putting the right answer last. The drawing's title block (9904) is now the
provisional value, the survey parcels are kept separately, the certificate reconciles it, and
`evaluate_node` rewrites `design.json` afterwards — which it never did, so the report said 9903 while
the artifact every consumer reads said otherwise. Encroachment is separated from zero clearance
(`edge.distance()` cannot go negative, so an outline **2.075 m over the boundary across 18.5 m —
38.39 m² outside the plot** — read as "built hard against the boundary" and was offered the
party-wall condition as its explanation). `HATCH (WALL)` classified as WALL because rules were tried
in dict order; `A-DOR` and `A-Furniture` (4,325 entities) matched nothing at all. `spatial/graph.py`
now resolves wall layers through the same table as the CAD model instead of testing for `"wall"` as
a substring.

Suite **286 → 436 passed / 1 skipped**. Details in [[pipeline]] §4 and §6; [[index]] banner updated.

## [2026-08-03] lint | Physically deleted long-untracked dead directories; merge-reconciled with a concurrent cleanup

Found that `backend_python/{dwfx,extractor,conversion,examples,fallback}` and the repo-root
`dwf_extractor_cpp/` were still physically present on disk (as untracked `__pycache__`/build
artifacts, 0 files under `git ls-files`) despite `CLAUDE.md`/`backend_python/README.md` claiming
they'd been deleted on 2026-07-21/2026-07-28 — those dates only ever removed them from git
tracking. Verified zero live imports via grep across `api/routes.py`, `process_dwg.py`, `flow/`,
and `backend_python/tests/`, then deleted them for real, plus git-tracked legacy DXF-era CLI tools
(`build_cad_model.py`, `build_relationships.py`, `pipeline/`, `compare_pipeline_runs.py`,
`analyze_data.py`) and an empty untracked `docs/archive/` (singular — a naming-drift leftover from
the real `docs/archived/` deletion). Pushing surfaced a merge conflict with a concurrent commit
(`c5ee3fe`) that had independently deleted `analyze_data.py`/`compare_pipeline_runs.py` but asserted
`build_cad_model.py`, `build_relationships.py`, and `pipeline/` are live, documented, standalone CLI
tools — not dead. No test imports those three as modules (only the library they wrap,
`cad.knowledge.KnowledgeBuilder`, is tested), but restored them per that commit's more specific
documentation rather than override it. Corrected the deletion-date wording in `CLAUDE.md` and
`backend_python/README.md` accordingly. Suite still 270 passed / 1 skipped after the merge.

## [2026-08-03] ingest | Chat/RAG-status false "not ingested" for jobs past the TTL sweep

Investigated a user report that previously-completed, already-ingested jobs showed "Waiting for
pipeline to complete before indexing" in the chat UI, while the newest run worked fine. Read
`api/routes.py`'s `_sweep_expired_jobs`/`_rag_status_path`/`rag_status`/`chat`, `rag/engine.py`,
`rag/store.py`, and `frontend/src/App.jsx`'s RAG-status polling. Root cause: `/rag/status/{job_id}`
and `/chat/{job_id}` both gated on the local `data/jobs/{job_id}/rag_status.json` file, which is
deleted by the documented TTL sweep once durable data is captured elsewhere (chunks to Weaviate,
compliance_report to Postgres) — so any job older than the TTL (default 24h) 404'd/503'd even
though its chunks were still in Weaviate and fully queryable; the frontend's poll silently
swallows the resulting error, leaving the UI stuck on its default "not_started" display. Fixed by
adding `_rag_readiness()`, which falls back to `rag/store.py`'s pre-existing but previously-unused
`WeaviateStore.count()` when the local status file is gone. 6 new tests
(`tests/test_api_rag_status.py`); suite 270 passed / 1 skipped, up from 264. See `wiki/pipeline.md`
§4 for the full writeup.

## [2026-08-03] ingest | RAG area-question fix (chunker evidence gap + design.json never ingested)

Investigated a user report that the RAG chatbot's "total buildup area" and "floor area" answers
didn't match the compliance report. Read `rag/chunker.py`, `rag/retriever.py`, `rag/generator.py`,
`compliance/plot_engine.py`, `design/models.py`, `design/annotations.py`, `design/site_geometry.py`,
and `api/routes.py`'s `_run_compliance_flow` end to end. Root cause: two independent ingestion gaps,
not the LLM. Fixed `rag/chunker.py::_chunk_compliance` to surface R-PLOT-COVERAGE's absolute
`built_up_area_sqm`/`plot_area_sqm` evidence keys (previously only the `observed_pct` derived from
them reached chunk text); added `rag/chunker.py::_chunk_design`, which reads `design.json` (the
flow's per-unit floor/area schedule) and was not ingested at all before this, since
`api/routes.py`'s copy-up step never copied it out of the flow's `compliance/` subdirectory. Also
updated `retriever.py`'s always-included chunk types and `generator.py`'s system prompt so the model
is told labelled-unit area and geometry-measured coverage are different quantities. 10 new tests
added (`tests/test_rag_chunker.py`, `tests/test_api_compliance_flow.py`); suite 264 passed / 1
skipped, up from 243. See `wiki/pipeline.md` §4 for the full writeup.

## [2026-07-21] ingest | Initial batch: docs/archived + root guides

Ingested all 27 files in `docs/archived/*.md` plus root `README.md`, `SETUP.md`, `INTEGRATION_GUIDE.md`
(and skimmed `CONTRIBUTING.md`), and the top-level layout of `api/`, `backend_python/*`, `frontend/`.
Synthesized into `wiki/architecture.md`, `wiki/pipeline.md`, `wiki/known-issues-history.md`, and
`wiki/project-status.md`. Key finding: the archived docs span two architectures — an abandoned W2D
binary-opcode reverse-engineering pipeline (native C++ extractor + Python coordinate/classification
layer) that was never confirmed working end-to-end despite several docs claiming "production ready" /
"all fixes implemented & tested", and the current DXF-first pipeline (CloudConvert → ezdxf → CAD model →
compliance) that superseded it on 2026-07-13 per `PROJECT_MIGRATION_REPORT.md` and
`MIGRATION_CLEANUP_REPORT.md`. Old W2D code was moved to `backend_python/fallback/w2d/`, not deleted.
No source files were modified; `docs/archived/`, `README.md`, `SETUP.md`, `INTEGRATION_GUIDE.md`, and all
code left untouched.

## [2026-07-21] lint | Code-grounded verification pass

Re-checked the initial doc-only synthesis above against actual current source: read `api/main.py`,
`api/routes.py`, `api/models.py`; skimmed every named `backend_python/` subpackage (`dxf`, `geometry`,
`spatial`, `relations`, `cad`, `compliance`, `regulations`, `rag`, `query`, `entity_store`, `knowledge`,
`dwfx`, `extractor`, `fallback`, `pipeline`) for file listings and top-level defs; ran
`python -m pytest tests -q` from `backend_python/`; ran `git log --oneline -30`; skimmed
`frontend/src`. Confirmed accurate: DXF-first pipeline is genuinely implemented end-to-end
(`process_dwf.py`, `pipeline/processor.py`), repo layout matches architecture.md, `fallback/w2d/` is
dead code with zero live imports elsewhere. Corrected/added: `regulations/` is not a code package (only
an example JSON config — `compliance/rules.py` holds the real rules); a complete, previously
undocumented RAG/query subsystem exists (`backend_python/rag/`, `backend_python/query/`) wired to
`/chat/{job_id}`, `/query/{job_id}`, `/rag/status/{job_id}` (git commit `ee0da9c`); test suite is now
160 passed / 2 failed (both cloudconvert mock-related, not pipeline-correctness) versus the archived
"113 passed, 0 failed" figure; frontend was redesigned (`185b50d`) since the archived docs; git history
is only 5 commits and does not corroborate the detailed multi-day migration timeline in
known-issues-history.md (that history predates this repo's git log). Updated architecture.md,
pipeline.md, project-status.md, known-issues-history.md, and index.md with "Verified against code"
notes and these corrections. No source code, `docs/archived/`, or root guides touched.

## [2026-07-21] lint | Deleted ingested-but-dead raw sources and confirmed-dead code

User asked to delete old/useless files now that this wiki holds the synthesized knowledge. Deleted:
`docs/archived/` (all 25 files — content fully preserved in known-issues-history.md and
project-status.md), `GITHUB_PREP.md` (a stale one-time cleanup checklist describing already-completed
past actions), root `output/` (leftover generated artifacts — SVGs, `decoded_w2d.json`,
`w2d_analysis.json`, etc. — from the old W2D pipeline run), `dwf_extractor_cpp/` (the C++ half of the
abandoned W2D pipeline), `backend_python/fallback/w2d/` (the Python half; confirmed zero live imports
in the prior lint pass above before deletion), and `backend/` (a stray directory containing only an
orphaned `requirements.txt`, unrelated to `backend_python/`). Root `README.md`, `SETUP.md`,
`INTEGRATION_GUIDE.md`, `CONTRIBUTING.md` were kept (live user-facing docs, not just raw ingest
sources) but had their stale references to the deleted paths fixed: `README.md`'s repository-layout
list, `CONTRIBUTING.md`'s C++ build-standards section and its "check docs/archived" pointer (now
points to `wiki/index.md`), and `backend_python/README.md`'s directory-roles/cleanup-policy sections.
Updated `wiki/index.md`'s "Raw sources" section to note the deletion. All deleted paths were tracked
in git except `docs/archived/` and `output/`, which were gitignored and removed directly with `rm -rf`.

## [2026-07-21] ingest | DWG-first pipeline via Aspose.CAD for Python (replaces CloudConvert/DXF)

Implemented the DWG-only extraction pipeline decided earlier in this session (no more DWF upload, no
CloudConvert conversion step). Chose Aspose.CAD for Python (local/in-process) over Aspose.CAD Cloud,
LibreDWG, ACadSharp, and Autodesk Platform Services after researching all five - LibreDWG was ruled out
as "incomplete/unreliable for complex entities" (same failure mode as the old W2D pipeline documented
in known-issues-history.md); ACadSharp requires a .NET interop boundary; APS Design Automation needs a
compiled AutoCAD plugin; Aspose.CAD Cloud reintroduces the same network-dependency architecture
CloudConvert already had. Before writing any integration code, verified Aspose.CAD's actual Python API
by installing `aspose-cad` in this repo's venv and live-introspecting a loaded CadImage (scraped
reference.aspose.com/docs.aspose.com pages were unreliable - some 504'd, and none mentioned the
required `aspose.pycore.cast()` step) - confirmed the entity/layer/block object model is solid and
verified end-to-end including recursive block/INSERT expansion, but found no reliable way to resolve
DWG source units ($INSUNITS-equivalent) via the Python API (documented as a known limitation, geometry
assumes millimeters with an explicit warning rather than a silent guess).

Added `backend_python/dwg/parser.py` (`AsposeDwgParser`, matches the existing `dxf.parser.DXFParser`
protocol) and `backend_python/dwg/pages.py` (`segment_dwg_pages`, groups already-parsed entities by
Aspose's per-entity layout tag instead of re-reading the file). Rewired `process_dwf.py`'s orchestrator
(function renamed `process_dwg`) and `api/routes.py` (`/upload` now requires `.dwg`, `input.dwg` instead
of `input.dwf`, no `converted.dxf` step) to use it. Deleted now-confirmed-dead code this rewrite
orphaned: `backend_python/conversion/` (CloudConvert client), `backend_python/pipeline/processor.py`
(a CloudConvert-based orchestrator scaffold that was already unused before this change - zero live
imports outside its own test), and their tests (`test_cloudconvert.py`, `test_conversion_architecture.py`,
`test_pipeline_architecture.py`, old `test_process_dwf.py`), replacing the latter with
`test_process_dwg.py` and `test_dwg_parser.py`. Left `pipeline/determinism.py`/`compare.py` in place
(self-contained, but confirmed to have been unused-scaffolding even before this change, not something
this change broke) and `dxf/parser.py`/`dxf/pages.py` (ezdxf/DXF path) in place as a secondary/legacy
path no longer in the live flow. Updated frontend upload dropzone/copy (`.dwg` instead of `.dwf`) and
`requirements.txt` (dropped `requests`, now unused; added `aspose-cad`). Verified: full test suite
160/160 passing; ran `process_dwg()` twice against the same fixture and diffed every output file
byte-for-byte (excluding timestamp/absolute-path/timing fields) with zero differences, confirming
determinism holds for the new pipeline. Updated architecture.md and pipeline.md accordingly.


## [2026-07-27] ingest | Relation-graph fix, RAG/Data-Viewer reconciliation, Supabase auth

Ingested three merged commits not yet reflected in the wiki: `c67c9d9` (relation-graph hang/OOM fix +
RAG collection-limit + Data Viewer timeout), `d8d710f` (merge reconciling that fix with a teammate's,
A4ityaMishra's, independent port of the same two production bugs plus a py3.10 `datetime.UTC` fix), and
`766f3a3` (merge bringing all of the above into `main`, which had independently gained a full Supabase
auth layer from `30f3849` that neither prior side had seen). Read the three merge-commit messages and
diff stats (`git show --stat`) rather than the full diffs - sufficient for a synthesis-level wiki entry;
did not re-read `cad/knowledge.py`/`spatial.py`/`topology.py`/`rag/store.py` line-by-line.

Key finding: the relation-graph hang traced to a 1000x unit-scale bug (DWG assumed mm, real file
authored in meters) compounding with a duplicate relation pass and an unbounded dedup cache - fixed with
a bbox NEAR-relation prefilter and `DWF_DWG_ASSUMED_UNIT` override. RAG's Weaviate free-tier
1-collection limit and `/results` payload-size problems were each independently fixed twice (by this
session and by a teammate) and reconciled, keeping the best of both. Auth (JWT via Supabase, `api/auth.py`,
`Depends(get_current_user)` on every route) was added by a teammate on a separate branch and merged in
afterward; flagged as **unverified end-to-end** per the merge commit's own admission (no `SUPABASE_URL`
in that environment - only 401-rejection behavior was confirmed, not a successful authenticated request).

Updated `wiki/pipeline.md` (new relation-graph-fix subsection under section 3, new endpoint rows and an
auth note + a merged-fixes subsection under section 5) and `wiki/index.md` (new "Latest" banner pointing
to this state). Did not touch `wiki/architecture.md` or `wiki/project-status.md` - no structural changes
to repo layout or component boundaries came out of these three commits, just bug fixes and an auth layer
already noted via the endpoint table. No source code touched.


## [2026-07-27] ingest | Determinism gap fixed (grid backend) + relation-math performance optimization

User asked to optimize the pipeline while guaranteeing 100% deterministic extraction. Rather than jumping
to performance work, first spawned a code-level investigation (not doc review) of the actual pipeline hot
paths post-07-22-fix. It surfaced a real, previously-undocumented determinism bug: `spatial/index.py`'s
`_GridBackend.intersects()` returned `list(some_set)` - since PYTHONHASHSEED is never pinned anywhere in
this repo, Python's per-process str-hash randomization means set iteration order (and therefore candidate
order) is not guaranteed stable across separate process runs of the same input. This fed into
`relations/engine.py`, `cad/topology.py`'s wall-pair loop, and `cad/spatial.py`'s BFS traversal
(`adj[cur] - visited`), none of which sorted output before serializing - contradicting `wiki/pipeline.md`'s
and `SETUP.md`'s existing claim that grid is "the safe default for determinism comparisons" (if anything
rtree, which doesn't route through Python set iteration, was the more order-stable of the two).

Confirmed the bug empirically before fixing anything: ran `process_dwg()` on `tests/fixtures/sample_entities.dxf`
twice, in two separate `python` subprocess invocations (necessary since hash randomization is fixed once
per process at startup - a single-process test would never have caught this), grid backend forced. Got a
different `relation_graph.json` edge order between the two runs, proving the bug was real and live, not
theoretical. Fixed by sorting at the root (`_GridBackend.intersects()` / `_RTreeBackend.intersects()` in
`spatial/index.py`, and the BFS queue extension in `cad/spatial.py`) plus a second independent guarantee at
each serialization boundary (`RelationGraph.to_dict()`, `TopologyReport.to_dict()`, `ConnectedGroup.to_dict()`
now sort their lists). Re-ran the same two-separate-process test post-fix: byte-identical output (via a
normalizer excluding only the documented timestamp/absolute-path/timing fields) under both the `grid` and
`rtree` backends.

Also optimized the actual remaining performance hot path the investigation flagged: `relations/evaluators.py`'s
`_segments_intersect` and `_min_shape_distance` did a full `O(segments_a × segments_b)` cross product with
no pruning - the dominant cost for long arc-densified polylines (`geometry/normalizer.py` emits up to ~192
points per bulged arc). Added a per-segment bounding-box prefilter (valid lower bound, so it changes
nothing about the result, only how many pairs reach the expensive exact math) plus an early exit at exactly
0.0 for the distance case. Verified behavior-identical against a naive reference implementation over 4,000
randomized trials (0 mismatches) before measuring ~10.7x / ~6.2x speedups on a realistic worst-case
(two ~190-segment near-parallel arc-densified curves).

Did not touch the intentional duplicate-relation-pass tradeoff `cad/topology.py:94-104` explicitly documents
(cad/knowledge.py's whole-drawing pass vs. relations/engine.py's second pass) - that's a deliberate
consistency-over-cost decision already reasoned about in-code, not a bug, and consolidating it carries real
risk of quietly diverging `cad_model.json` from `relation_graph.json`. Also did not parallelize relation
detection itself (only per-page geometry normalization is parallelized today, via `ProcessPoolExecutor` in
`geometry/normalizer.py`, off by default) - spatially partitioning relation detection across processes would
need a halo/overlap-region scheme to avoid missing cross-partition relations, and there's no full-scale
fixture in this repo to validate that kind of change against; flagged as a possible future direction, not
attempted. Full 160-test suite passes unchanged. Updated `wiki/pipeline.md` (extended the section 3
relation-graph-fix note with this determinism fix and the evaluator optimization). No source files in
`docs/archived/` or root guides touched (already deleted).

## [2026-07-28] ingest | Account-wide Postgres persistence + chat history sidebar UI

Implemented on branch `feature/account-persistence` (not yet merged to `main`), scoped down from an
earlier "persist everything" idea to just the compliance report: user confirmed only
`compliance_report.json` needs durable cross-session storage (small, a few KB) since RAG/Weaviate
already durably stores the rest of a job's searchable content, and raw pipeline artifacts can stay
ephemeral local scratch files. Added `db/migrations/0001_jobs_chat_persistence.sql` (`dwf_jobs`,
`dwf_chat_messages` tables + RLS policies, `auth.uid() = user_id`) and `api/db.py` (service-role
`supabase-py` client wrapper, no-ops when `SUPABASE_SERVICE_ROLE_KEY` unset so filesystem-only local
dev still works). Wired into `api/routes.py`: `_persist_job_to_db()` called on upload/process-start/
complete/fail; `GET /jobs` reads from Postgres when configured, falls back to the original
`job_meta.json` filesystem scan otherwise; `GET /results/{job_id}/raw/compliance_report` falls back to
Postgres if the local file was already swept; new `GET /chat/{job_id}/history` endpoint; `POST
/chat/{job_id}` (previously unauthenticated — a real pre-existing bug, fixed here) now persists each
turn via `db.append_chat_message`. Added `_sweep_expired_jobs()`, a TTL cleanup for `data/jobs/
{job_id}/` scratch directories (default 24h after terminal status + completed RAG ingestion, 3x longer
for jobs with no RAG status at all, as a safety net for pre-RAG-era jobs) - only runs when Postgres
persistence is configured, so nothing is deleted without a durable copy of the compliance report first.

Named the tables `dwf_jobs`/`dwf_chat_messages` rather than `jobs`/`chat_messages` after discovering
(via `information_schema.columns`, `pg_policies`, `pg_constraint` introspection queries in the Supabase
SQL editor) that a `jobs` table already existed in the shared Supabase project, owned by a teammate's
org-scoped auth system (`org_id uuid not null` with a FK, RLS via `auth_user_org_ids()`) - this
backend has no org-membership resolution logic, so extending that table wasn't safe to do blind.
Parallel table now, with an explicit plan to migrate into the unified `jobs` table once org_id
assignment for DWF uploads is resolved with whoever owns that system - not yet confirmed as of this
entry.

Frontend: added `frontend/src/components/ChatJobList.jsx`, a sidebar on the Chat page (Claude-style)
listing completed runs, wired to `handleSelectChatJob()` in `App.jsx` and the `/chat/{job_id}/history`
endpoint above - closes a real UX gap where the Chat page only ever showed the current session's job
with no way to reopen a past, already-persisted conversation. Updated `wiki/architecture.md` (repo
layout + job artifacts sections) and `wiki/pipeline.md` (section 5, new persistence subsection + new
endpoint row). Obsidian vault (`~/Desktop/IDCT/Projects/`) updated in the same pass — see that vault's
own note history.

## [2026-07-28] ingest | RAG retrieval fix: aggregate questions were silently answered wrong

User reported the RAG chat only ever answering from "page 1" of a multi-page drawing even when asked
about totals across all pages, and separately "how many doors" giving an answer that didn't match the
actual building. Root-caused (not fixed on first guess) to `rag/retriever.py`'s `HybridRetriever`:
`top_k=8` hybrid search is pure-relevance-ranked with no guarantee any specific chunk type survives
into the top 8, so `chunker.py`'s precomputed aggregate chunks (`chunk_type` "project"/"page"/
"spatial_summary"/"compliance_summary" - the only chunks with correct cross-page/cross-building totals)
routinely lost the ranking to dozens of individually-scored per-room chunks and never reached the LLM.
Fixed incrementally in two commits as more instances of the same pattern surfaced (rooms first, then
doors/windows) by having `retrieve()` run a second unranked `fetch_objects` query filtered to those four
`chunk_type`s and merging them into every response, deduped by text, regardless of hybrid rank. Query-
side fix, applies retroactively to already-ingested jobs.

Explicitly flagged to the user as a partial fix, not a systemic one: any aggregate question without a
precomputed summary chunk (e.g. total wall count - no such chunk exists) is still vulnerable to the same
failure mode, since the retriever still has no way to know a question needs a *complete* answer instead
of a *relevant* one. Recommended, not built: a structured-query tool call against the source JSON for
answer-quality-critical questions (counts, compliance pass/fail, measurements), reserving RAG for
qualitative/descriptive queries.

While investigating, also surfaced (and, per user's push-back, re-verified against a genuinely
post-Aspose-migration job rather than trusting the first job checked, which turned out to predate the
migration commit by ~30 minutes): classified door/window entity counts (`cad_model.json`) and
deduplicated opening-detection counts (`building_spatial_model.json`) disagree by a large margin (161
vs. 7 doors on job `33861778`, 2026-07-22) because they count different things (symbols vs. physical
openings) - not a bug. But window classification looks like a genuine, separate bug: `window_count: 0`
in `cad_model.json` despite the same job's layer table containing `WINDOW`/`A-WIN`/`WINDOW_TEXT` -
windows appear to never be classified at all, likely in `cad/classifier.py`/`cad/layer_classifier.py`,
upstream of opening detection. Not yet investigated further. Updated `wiki/pipeline.md` section 4 and
`wiki/project-status.md` (new "Verified directly against code (2026-07-28)" section, plus a banner
correcting the 2026-07-21 section's stale DXF-first/CloudConvert claim - that section predated the
same day's later DWG/Aspose migration commit and was never updated to match, even though
`wiki/architecture.md`/`wiki/pipeline.md`/`wiki/log.md` already had it right).

## [2026-07-28] ingest | Room-detection undercount fix (GitHub issue #5, git `a493cbe`)

Read GitHub issue #5 ("Room detection undercounts rooms ~7x on multi-room buildings; RAG chat
gives wrong totals", filed by teammate Nav Yadav) and its fix commit `a493cbe`, merged straight to
`main` (this repo's convention of merging feature branches with explicit merge commits was
bypassed for this one - it landed directly). Two independent root causes: (1)
`backend_python/spatial/rooms.py::detect_rooms()` required an entire wall-graph connected
component to be degree-2 everywhere before emitting any room polygon - any T/X-junction where an
interior partition wall met another wall (normal in real multi-room floor plans) discarded the
whole component, not just that junction, so only fully isolated single-loop rooms survived (real
job: 175 classified ROOM entities -> chat reported 26 rooms). This cascaded because
`detect_spatial_containment()` only attaches doors/windows to rooms that got a polygon, so doors in
undetected rooms never got a `room_id` (963 classified DOOR entities -> chat manually summed only
58 from the 7 rooms it could see). Fixed by switching to `shapely.ops.polygonize()` for planar-face
extraction; `shapely>=2.0` added to `requirements.txt`; regression test added
(`backend_python/tests/test_room_detection.py`, covers the exact shared-wall T-junction case: old
code 0 rooms, new code 2). (2) Independently, `backend_python/rag/generator.py`'s system prompt
never told the model that `project`/`page`/`spatial_summary`/`compliance_summary` chunks are
authoritative totals vs. per-entity chunks being a partial sample, so even with the correct
aggregate already force-included in retrieval context (this session's earlier 2026-07-28 retrieval
fix), the model would still manually sum a small sample instead of quoting the number it had.

Updated `wiki/index.md` (new top banner, superseding the persistence/RAG-retrieval banner as
"latest"), `wiki/pipeline.md` section 4 (new bullet on the fix, plus an added staleness caveat on
the existing 161-vs-7-doors/window-count-0 bullet - both of those numbers came from job `33861778`,
processed 2026-07-22, which predates this fix and flows through the same `spatial/` pipeline code
that changed), and `wiki/project-status.md` (new bullet in the "Verified directly against code
(2026-07-28)" section, account-persistence bullet updated to reflect it's now merged to `main` per
this session's earlier merge, and the window/door bug bullet marked as needing re-verification on a
post-fix job before being trusted). Explicit note for future readers: any job processed before
2026-07-28 (commit `a493cbe`) has room/door-attribution data baked into
`building_spatial_model.json`/`building_knowledge_model.json` from the old buggy algorithm and is
not auto-regenerated - reprocess before trusting room or door counts from an old job.

## [2026-07-28] ingest | Room-detection hardening: confidence scoring, ARC walls, adaptive threshold, unmatched openings

Session was interrupted mid-implementation (terminal closed) and resumed from the uncommitted working
tree via `git diff`; this is a follow-up to commit `a493cbe`'s planar-face room-detection fix above
(logged concurrently by another session; both entries reconciled here after a rebase conflict), not a
fresh request. Read `spatial/graph.py`, `spatial/rooms.py`, `spatial/topology.py`, `rag/chunker.py`,
`knowledge/builder.py` (both committed state and the pending diff) to verify the change was complete
and self-consistent before committing as `30e8717`.

Four changes, all in the spatial/knowledge/RAG path: (1) per-wall confidence (0.75 clean layer-match,
0.35 `geometry_fallback` guess) now propagates to room confidence (min of bordering walls) and page
confidence (average of rooms), replacing flat `0.85`/`0.9` constants in `knowledge/builder.py`; (2)
standalone ARC entities are tessellated into wall-graph segments, since only LINE/POLYLINE/LWPOLYLINE
were previously recognized and any curved wall silently broke its room's boundary closure; (3)
`detect_openings()`'s matching threshold is now adaptive off the drawing's own median wall length
instead of a hardcoded 500mm, since drawing units are assumed-mm, not verified; (4) doors/windows with
no wall within threshold are now recorded in a new `unmatched_openings` array, surfaced as a
`spatial/topology.py` warning and a caveat appended to the RAG `spatial_summary` chunk, instead of
silently vanishing from door/window counts.

Verified via `.venv/Scripts/python -m pytest -q` (not system Python, which lacks `shapely` and fails
spatial-module collection entirely) — full suite 164 passed, 0 failed, up from the previously-known
160/2 (the 2 known `test_cloudconvert.py` mock failures no longer reproduce). Updated `wiki/pipeline.md`
section 4 (this hardening pass's bullet, appended after the `a493cbe` entry logged above) and
`wiki/project-status.md` (test count, new hardening bullet cross-referencing the still-open window-
classification bug — this change surfaces unmatched openings but doesn't fix root-cause window
misclassification in `cad/classifier.py`). Committed and pushed to `main` directly, no PR, per this
repo's usual workflow.

## [2026-07-28] ingest | Compliance flow migrated off CloudConvert/DWF to DWG-only

Read `backend_python/flow/*`, `design/dxf_reader.py`, `guidelines/*`, `report/pdf.py`,
`dwg/parser.py`, `conversion/cloudconvert.py`, and probed a real 7 MB Sharjah submission DWG with
both GNU LibreDWG 0.14 and aspose-cad 26.6. Resolved a standing contradiction the wiki flagged but
had not localized: root `CLAUDE.md` said the live architecture was DXF-first via CloudConvert while
`wiki/index.md` said DWG-first via Aspose. Both were half right — `process_dwf.py` was migrated on
2026-07-21, but `flow/` (the LangGraph pipeline that renders the compliance PDF) was never touched
and was still the CloudConvert path. That is now migrated.

What the drawing probe established, since none of it is guessable from the docs:
- The certificates are **not** reachable via `IMAGEDEF` (external filename only, no pixels shipped)
  or `PDFUNDERLAY` (same). They are `OLE2FRAME` entities embedding an OLE compound document whose
  `CONTENTS` stream is a complete BMP. Aspose.CAD exposes no OLE payload bytes, and the raw DWG
  cannot be byte-scanned for them because R2004+ compresses the object stream — the compound-document
  magic occurs zero times in the file. Hence LibreDWG's `dwgread -O JSON`, streamed line by line
  (a 7 MB DWG expands to ~160 MB of JSON, with single `data` fields up to ~7 MB on one line).
- Contrary to the prior assumption recorded in `flow/nodes.py` and `guidelines/extractor.py`'s error
  text ("a source .dwg usually carries only low-resolution OLE cert previews"), the embedded
  certificates are full-page scans and OCR cleanly: Gemini read plot 9903's area, survey no, owner,
  dimensions, G+M+1, 3.0/3.0 setbacks and the parking condition correctly from them.
- **Dimension values are stored apart from their labels.** Each dimension renders into an anonymous
  `*D####` block holding the arrows and an MTEXT label (e.g. `SETBACK`); the number lives on the
  DIMENSION entity as `actual_measurement` and appears as text nowhere. CloudConvert had hidden this
  by exploding dimensions into text during DXF conversion, so reading the DWG directly found all 28
  SETBACK callouts and zero distances. `design/dwg_reader.py` re-pairs them; modal setback 3.0 m
  (17 of 28) now matches the reference report.
- **A DWG embeds the neighbours' certificates too** — the sample carries plot certificates for both
  9903 (subject) and 9966. The old "first plot certificate wins" logic silently mixed 9966's area,
  owner and survey number into a 9903 report. `guidelines/extractor.py` now selects the plot
  certificate matching the planning-conditions `plot_no`, and declines to enrich rather than guess
  if none matches. Same reason the drawing's own plot-number detection is only a candidate list:
  neighbours are labelled `PLOT 9901`/`PLOT 9902` more often than the subject plot is labelled, so
  frequency cannot elect the subject — the certificate is authoritative and `plot_engine.py`
  reconciles against the list.

Changes: added `dwg/ole_rasters.py`, `design/dwg_reader.py`, `design/annotations.py` (pure analysis
split out of the deleted `design/dxf_reader.py`); rewrote `flow/nodes.py`/`graph.py`/`state.py`
(`convert` → `read_drawing`, DWG-only, `.dwg` enforced); deleted `backend_python/conversion/`;
renamed `DesignModel.source_dxf` → `source_drawing`; `report/pdf.py` now credits the DWG in its
method note, prefers the certificate over the drawing for road/corridor widths (a sheet annotates
every road it touches — the drawing's own figure gave 60.96 m where the certificate says 30 m), and
says "DWG Compliance System". Two `guidelines/gemini.py` prompt fixes, each verified against the
real certificates: plot_no/survey_no were being transposed once road extraction was requested, and
`zone` came back in Arabic (which the Latin-only PDF font drops to an empty row) — now explicitly
transliterated, giving "Muzeira'a / Al Rahmaniya" as in the reference report.

Verified end to end on the sample DWG with `--backend gemini`: verdict CONDITIONAL, 4 passed /
0 failed / 2 to verify / 1 n/a, identical to the reference report produced by the old DWF pipeline,
with plot facts (9903, 86/7971, 645 m², 30 × 21.5 m, owner, 30 m road) matching exactly. Suite went
160 → 187 passed / 1 skipped (`test_ole_rasters.py`, `test_design_annotations.py`,
`test_guideline_extractor.py`; the skip is a real-DWG integration test gated on `DWG_TEST_SAMPLE`).

Not done, flagged rather than actioned: `dwfx/` and `extractor/` (the DWF/DWFx readers) are now
unreachable — only their own tests and `examples/*_dwf.py` import them, and no input path produces a
DWF. Left in place; deleting them is the maintainer's call. Also note the flow now reads the whole
drawing set rather than one plotted sheet, so unit/area totals cover every sheet in the DWG
(2616 m² over 32 units vs the reference's 377 m² over 10) — the verdict is unaffected but scoping
the design read to the subject plot's layouts via `dwg/pages.py` is a possible follow-up.

## [2026-07-28] lint | Scope design read to placed geometry; delete dead DWF/W2D-era code

Two follow-ups to the same day's DWG migration ingest.

**Accuracy — the design read now covers only geometry actually placed in the drawing.** The
migration entry above flagged that the flow read the whole drawing set (32 units / 2,616 m² against
the reference report's 10 units / 377.38 m²) and guessed page segmentation might be the fix. It was
not a paging problem. Probing the sample DWG showed it defines **4,012** blocks but places only
**188**; the unreferenced remainder is three other buildings' floor plans left in the block table.
`design/dwg_reader.py` now walks model space, the `*Paper_Space*` layouts, and the INSERT closure
from them, instead of iterating every block definition. Two Aspose traps found on the way:
`CadImage.entities` is *not* model space (100 entities vs the `*Model_Space` block's 5,357), and
paper space is exposed as `*Paper_Space*` blocks rather than through the per-entity
`layout_tab_name` tag that `dwg/parser.py`'s docstring describes; both roots are merged and
deduplicated by entity handle. An all-blocks fallback (with a warning) keeps an unusual drawing from
silently producing an empty design.

Result now matches the reference report exactly where it previously did not: 10 units, total
labelled area **377.38 m²** (byte-identical), uses `commercial, residential, studio` (the spurious
`office` came entirely from unplaced blocks), modal setback 3.0 m, and road width **30 m** read
correctly from the drawing itself rather than picking 60.96 m off an unplaced sheet. Verdict is
unchanged (CONDITIONAL, 4/0/2/1) but the "As designed" land-use cell and the whole supporting-evidence
table are now right. Added `tests/test_dwg_reader_scope.py` (10 tests over the traversal rules with
Aspose stubbed: orphan exclusion, transitive INSERT closure, paper-space roots, handle dedup,
repeat-insert and self-reference termination, dimension pairing, fallback).

**Cleanup — deleted, after confirming zero live imports for each:** `backend_python/dwfx/` and
`backend_python/extractor/` (the DWF/DWFx readers, unreachable since input became DWG-only) with
`tests/test_dwfx.py`, `test_extractor.py`, `test_inspection.py` and `backend_python/examples/`;
the W2D-era ad-hoc scripts that all read the `output/` directory deleted back on 2026-07-21
(`analyze_data.py`, `verify_enrichment.py`, `generate_svg.py`, `generate_index.py`,
`generate_all_svgs.py`) and `cad/integration.py` (Phase 14.5 `context_w2d.json` enrichment);
and `INTEGRATION_GUIDE.md`, whose entire content was code samples for the now-deleted `extractor`
package. Dropped `cloudconvertapi.txt` and the `dwf_extractor_cpp/` entries from `.gitignore`.

Rewrote root `README.md` and `SETUP.md` for the DWG-only architecture — they had still described
`DWF → CloudConvert → DXF` and told users to set `CLOUDCONVERT_API_KEY`. Both now document the
LibreDWG prerequisite, the `.dwg`-only upload, the `run_flow.py` compliance flow, and the real env
vars; note the `DWF_`-prefixed variable names (`DWF_SPATIAL_INDEX_BACKEND`, `DWF_NORMALIZE_WORKERS`,
`DWF_DWG_ASSUMED_UNIT`) are kept as-is since they are actual code identifiers. Correspondingly
corrected root `CLAUDE.md`, which had listed the root guides as unmaintained "raw historical
sources" — `docs/archived/` was that, and it is gone; the root guides are user-facing and are now
maintained.

Suite: 159 passed / 1 skipped (was 187/1 — the delta is the 38 tests removed with the DWF packages,
minus the 10 new scope tests). The skip remains the `DWG_TEST_SAMPLE`-gated real-DWG test, which
passes when supplied.

Not done: `process_dwf.py` still has its DWF-era filename (it runs the DWG pipeline; `api/routes.py`,
`pipeline/__init__.py` and `geometry/normalizer.py` reference it by name). Renaming it is a
mechanical but cross-cutting change and was left alone deliberately.

## [2026-07-28] lint | Rename DWF_* settings to DWG_*; rename process_dwf.py to process_dwg.py

The two DWF-era names the earlier entries deliberately left alone.

**Settings renamed `DWF_*` -> `DWG_*`.** Six variables: `DWG_SPATIAL_INDEX_BACKEND`,
`DWG_NORMALIZE_WORKERS`, `DWG_JOB_TTL_HOURS`, `DWG_DOMAIN_PROFILE`, `DWG_DOTENV_OVERRIDE`, and
`DWG_ASSUMED_UNIT` — the last dropping the doubled prefix of `DWF_DWG_ASSUMED_UNIT`. Rather than a
bare rename, added `backend_python/envvars.py` with a `getenv()` that falls back to the former name
and warns once per variable. The fallback is not politeness: a silently-ignored
`DWF_DWG_ASSUMED_UNIT` reverts geometry to the default millimetre assumption, which is precisely the
1000x unit-scale bug behind the multi-hour hang / ~24GB crash recorded above — a setting that stops
applying without saying so is worse than one that fails loudly. All eight read sites now go through
it (`api/main.py`, `api/routes.py` x2, `dwg/parser.py`, `geometry/normalizer.py`,
`process_dwg.py` x2, `spatial/index.py`); `tests/test_envvars.py` includes a guard test that walks
`backend_python/` and `api/` and fails if any non-test module mentions a legacy name directly, so a
call site cannot quietly revert to `os.getenv`.

**`process_dwf.py` -> `process_dwg.py`** (via `git mv`, history preserved). It has run the DWG
pipeline since 2026-07-21 and its function was already `process_dwg()`. Updated the importers
(`api/routes.py`, `tests/test_process_dwg.py`) and the prose references in `pipeline/__init__.py`
and `geometry/normalizer.py`. Also retitled the FastAPI app "DWG Compliance Extraction API".

Verified the API actually imports rather than assuming it: installed the missing `fastapi`, `PyJWT`
and `supabase` deps and imported `api.main` end to end — app builds, router registers, and
`DEFAULT_DOMAIN_PROFILE` / `_JOB_TTL_HOURS` resolve through the new helper. Suite 159 -> **169
passed / 1 skipped**, and `run_flow.py` still produces the same report on the sample DWG.

Docs: renamed the variables across `.env.example`, `README.md`, `SETUP.md`, `CONTRIBUTING.md`,
`flow/README.md`, `wiki/architecture.md` and `wiki/pipeline.md` (historical log entries keep their
original names). Corrected two claims left stale by the previous entry: `flow/README.md` still
listed "the design read covers every sheet in the DWG" as a limitation (fixed by the placed-geometry
scoping), and `wiki/pipeline.md` §1 still described `dwfx/` and `extractor/` as available fallbacks
after they were deleted. Reconciled the test-count figures in `CLAUDE.md`, `wiki/index.md` and
`wiki/architecture.md`, and dropped `CLAUDE.md`'s reference to `tests/test_cloudconvert.py`, which
has not existed since 2026-07-21.

## [2026-07-28] lint | Compliance report was never reaching the app; wired the flow into /upload

Traced the actual `/upload` -> extract -> persist -> UI path end to end, prompted by the question
"is this happening in the real program?". Steps 1-2 worked; step 3 did not exist.

**What was verified by running it, not reading it.** Reproduced `_run_pipeline`'s exact call on a
real 7 MB submission DWG: `process_dwg(..., skip_compliance=True)` finishes in **8.8s**,
`conversion_status=completed`, no errors, 15 artifacts (2 MB `dxf_semantic.json`, 2 MB
`cad_model.json`, 42 MB `relation_graph.json`, spatial/knowledge models). And
`compliance_report.json exists: False`.

**The break.** `api/routes.py` hardcoded `skip_compliance=True` with a note that "an agentic AI step
will replace it", and the LangGraph flow was never referenced from `api/` or `frontend/` at all —
it was CLI-only. So: no `compliance_report.json` -> `_persist_job_to_db` stored
`compliance_report=null` -> `/jobs` returned `has_compliance_report: false` -> `ScanList.jsx`'s
`clickable = status === "completed" && scan.has_compliance_report` left **every** completed scan
disabled, making `ScanDetail` (the Compliance Report view) permanently unreachable. Worth noting for
anyone reading the old docs: the Dashboard *did* work (EntitySummary/DownloadableFiles off
`/results`); it was only the Documents/scans page that was dead.

Also worth recording: the extraction JSON is **not** "ingested into the database" in any sense —
`dwf_jobs` holds only `job_id, user_id, filename, status, created_at, compliance_report`. Artifacts
live on the filesystem under `data/jobs/{job_id}/` and RAG chunks go to Weaviate. With
`compliance_report` always null, the 24h TTL sweep was deleting jobs whose durable record contained
no analysis whatsoever. (Left alone at the user's direction — wiring the report largely resolves the
premise, since the sweep now has something real to have captured.)

**Fix.** Added `api/routes.py::_run_compliance_flow`, called from `_run_pipeline` after extraction
and before `_collect_extracted_info` so aggregation and the DB upsert both see the report.
`process_dwg` keeps `skip_compliance=True` — its engine checks interior egress, a different question
from the municipal plot conditions. Three things the wiring had to get right:

- **Manifest collision.** Both orchestrators write `run_manifest.json`, and the Data Viewer expects
  `process_dwg`'s. The flow therefore runs in `data/jobs/{job_id}/compliance/` and only
  `compliance_report.json` / `.pdf` are copied up. Verified after a real run that the surviving
  manifest is still `process_dwg`'s (`conversion_status`/`entity_counts`/`normalized_pages` keys).
- **Non-fatal.** The flow needs `dwgread`, a Gemini key, and a drawing that actually embeds its
  certificates — none of which extraction needs. A failure logs a warning event and leaves the job
  `completed` without a report, rather than throwing away a good extraction (same treatment RAG
  ingestion gets). `DWG_COMPLIANCE_FLOW=0` disables it; `DWG_GUIDELINE_BACKEND` selects the OCR
  backend (default `gemini`).
- **PDF was unservable.** `results_raw` hardcoded `media_type="application/json"`, which would have
  delivered the PDF as an unopenable file. Added `_ARTIFACT_MEDIA_TYPES` (per-suffix) and a
  `compliance_report_pdf` artifact, plus a "Download PDF" button in `ScanDetail.jsx` fetched through
  the authenticated client (a plain link carries no bearer token).

**Verified end to end after the change**, on the real DWG through `_run_pipeline`: status
`completed`; events show "Compliance report generated: CONDITIONAL"; both report files present;
`process_dwg`'s manifest intact; `/jobs` now returns `has_compliance_report: true` so the scan is
clickable; the mocked `upsert_job` payload carries the full report (summary + 7 evaluations);
`extracted_info.json` lists it with an empty `missing_files`. RAG ingestion failed in this
environment only because `openai` is not installed — non-fatal, as designed.

Added `tests/test_api_compliance_flow.py` (7 tests: artifacts land where the DB/UI look, manifest not
clobbered, failure is non-fatal and *reported* rather than silent, env kill-switch, verdict surfaced
as an event, both artifacts exposed, PDF not served as JSON). Skipped automatically when the API's
own deps are absent, since `backend_python/`'s suite otherwise has no reason to import `api/`.
Suite 169 -> **176 passed / 1 skipped**.

## [2026-07-28] lint | Dropped the LibreDWG dependency; certificates come from Aspose.CAD

`dwg/ole_rasters.py` no longer shells out to GNU LibreDWG's `dwgread`. The certificate payloads are
available directly as **`CadOle2Frame.binary_data`** in Aspose.CAD, which the earlier entry above
asserted was impossible.

That assertion was wrong, and worth recording how: the conclusion came from an entity-type census
printed with `Counter.most_common(18)`. The sample DWG has 26 distinct entity types and only 6
`CadOle2Frame` entities, so they fell outside the truncation and the type looked absent. Aspose had
been parsing them the whole time. The reasoning about DWG compression was correct and still holds
(the compound-document magic appears zero times in the raw file) — it just argued for the wrong
conclusion, since Aspose decodes the section itself.

Verified equivalence before switching: the Aspose path yields **5 images, pixel-identical** to the
LibreDWG output (same dimensions and same SHA-256 over the decoded RGB buffers — 415x570, 527x758,
603x863, 1111x768, 1135x309), and skips the same single non-picture OLE object (an embedded Excel
sheet, which stores a `Package` stream instead of `CONTENTS`). The OLE→image half of the module
(`_image_from_ole`) is unchanged; only the payload source changed.

Why it matters beyond tidiness: LibreDWG was a 59 MB native binary (31 MB of it a single DLL) that
had to be installed and pointed at with `DWG_LIBREDWG_DIR` on **every machine running the backend** —
a deployment step no amount of `pip install` covered, and one that would have had to be solved again
for any Linux host. `aspose-cad` is already in requirements.txt. Every trace of the dependency is
gone: `DWG_LIBREDWG_DIR` / `DWG_LIBREDWG_DWGREAD` removed from `.env.example`, the prerequisite and
troubleshooting sections dropped from `SETUP.md` and `README.md`, and the notes in `requirements.txt`,
`flow/README.md`, `flow/nodes.py`, `run_flow.py`, `api/routes.py`, `CLAUDE.md` and
`wiki/architecture.md` corrected. Raster filenames are now keyed by the DWG's own entity handle
(`ole6CDEAD`) rather than LibreDWG's JSON index.

This also removed the only reason the extraction step was slow: no more spawning a subprocess that
expands a 7 MB DWG into ~160 MB of JSON just to reach 6 entities.

Verified end to end with `DWG_LIBREDWG_DIR`, `LIBREDWG_DIR` and `DWG_LIBREDWG_DWGREAD` all unset and
`dwgread` absent from PATH: `_run_pipeline` completes, "Compliance report generated: CONDITIONAL",
both report files written, `/jobs` reports the scan as clickable, and the PDF still carries plot
9903's correct facts (645 m², 30 x 21.5 m, survey 86/7971, 30 m road, zone Muzeira'a / Al Rahmaniya).
Suite 176 -> **174 passed / 1 skipped** (the two removed tests covered `find_dwgread`'s resolution
order, which no longer exists); the real-DWG integration test passes with no env vars set at all.

## [2026-07-28] ingest | Org-scoped persistence + BCNF fix (GitHub issue #8, git `7c2cf85`)

Read the request to org-scope `dwf_jobs`/`dwf_chat_messages` now that PR #6 (`api/org.py`'s
`get_current_org`) was merged and the one real test account was assigned to an org, plus an explicit
ask to audit the whole persistence schema for BCNF compliance rather than just wiring in org_id.

Confirmed via the live Supabase schema (PostgREST OpenAPI introspection, not just docs) that the
pre-existing org-scoped `jobs` table has no `filename`/`compliance_report` columns and there is no
unified `chat_messages` table at all - so "migrate into the unified table" as originally scoped in
`wiki/project-status.md`/the Obsidian vault's `DWF-Account-Persistence-Scope.md` isn't a straight
data copy; it would mean altering a table owned by another team's system. Chose instead to keep
`dwf_jobs`/`dwf_chat_messages` as their own tables and org-scope them directly, avoiding any
cross-team schema coordination.

Wrote `db/migrations/0003_org_scope_dwf_tables.sql`: added `org_id` (not null, FK to
`organizations`) to `dwf_jobs`, backfilled from `memberships` (verified beforehand that the backfill
was unambiguous - the one uploader with data belongs to exactly one org). Updated RLS on `dwf_jobs`
to check org membership instead of `auth.uid() = user_id`.

BCNF audit of the whole schema (`dwf_jobs`, `dwf_chat_messages`, `organizations`, `memberships`, the
pre-existing `jobs` table) found one real, pre-existing violation: `dwf_chat_messages.user_id` was
functionally dependent on `job_id` (every message in a job has the same owner) but `job_id` was not
a key of that table (`id` is - many messages share one `job_id`), so `user_id` was duplicated
identically across every message row of a job. Confirmed directly in the live data before writing
the fix. Dropped the column in the same migration; ownership is now derived via a join through
`dwf_jobs.job_id` - both in the updated RLS policy and in `api/db.py`'s `get_chat_history`, using a
PostgREST embedded-resource filter (`dwf_jobs!inner(org_id)`). No other table had this class of
issue.

Updated `api/db.py` (`list_jobs`/`get_compliance_report`/`get_chat_history` now take `org_id`;
`append_chat_message` no longer takes or stores `user_id`/`org_id` at all; new `get_job_org(job_id)`
helper) and `api/routes.py` (wired `Depends(get_current_org)` into `/jobs`, `/upload`,
`/results/{job_id}/raw/{artifact}`, `/chat/{job_id}`, `/chat/{job_id}/history`; `/chat/{job_id}` now
403s on an org mismatch, but still allows jobs with no recorded org through rather than locking out
everything uploaded before this fix).

Had the user run the migration manually via the Supabase SQL editor (no DDL access via the
service-role REST client). Verified afterward against the live schema and live data, not just the
test suite: introspected the post-migration column list directly (`dwf_jobs.org_id` present,
`dwf_chat_messages.user_id` gone), then called `list_jobs`, `get_job_org`, `get_chat_history` (12
messages round-tripped correctly through the new join for a job that had chat history before the
migration), and `get_compliance_report` directly against production data. 178 passed / 1 skipped
(unrelated, gated on `DWG_TEST_SAMPLE`) after the code changes.

Filed GitHub issue #8 (user-story format, matching issue #5's convention) documenting this
retrospectively with acceptance criteria checked off. Updated `wiki/index.md` (new top banner),
`wiki/pipeline.md` (new subsection at the end of section 5), and `wiki/project-status.md` (new
bullet in the "Verified directly against code (2026-07-28)" section).

## [2026-07-28] ingest | Parallel Gemini OCR in guidelines/extractor.py

Prompted by "are we already using multithreaded performance for the pipeline? can we have it be
async or run in parallel?" Investigated the concurrency model end to end: `/process/{job_id}` was
already concurrent *across* jobs (FastAPI `BackgroundTasks` on a sync handler runs via Starlette's
threadpool dispatch), and `geometry/normalizer.py` already parallelizes multi-page normalization
with a `ProcessPoolExecutor`. Within a single compliance-flow run, though, `guidelines/extractor.py`
read every certificate raster's Gemini OCR result in a plain sequential `for` loop — pure I/O-bound
network calls with no dependency between rasters.

Changed `extract_planning_rules` to resolve cache/seed hits synchronously first (cheap local
hashing), then fire only the live-extraction cache misses through a `ThreadPoolExecutor`
(`DWG_OCR_WORKERS`, default 4, read via `envvars.getenv` following the same pattern as
`DWG_NORMALIZE_WORKERS`). Results are reassembled in original raster order (not completion order)
before certificate selection, since `_select_plot_certificate`'s "first match wins" tiebreaking and
`conditions[0]` both depend on raster order, not arrival order. Added
`TestLiveExtractionConcurrency` in `tests/test_guideline_extractor.py`, mocking `_live_extract` with
a 0.2s sleep per call across 3 rasters and asserting total wall time stays under 0.5s (would be
>=0.6s serial). 179 passed / 1 skipped (up from 178 — the new test).

Left `flow/graph.py`'s `read_drawing`/`parse_design` sequential as-is; its own docstring already
documents this as a known, deliberately-not-taken parallelization opportunity (kept sequential for
deterministic ordering), and it's a much smaller win than the OCR loop. Updated `wiki/pipeline.md`
section 0 with a new "Concurrency, added 2026-07-28" paragraph.

## [2026-07-29] ingest | Geometry-backed plot compliance: the extraction pipeline finally reaches the report

Prompted by "make the municipal compliance report actually use the extraction pipeline's geometry
outputs — right now it ignores all of them." Confirmed the premise first: `_run_pipeline` runs
`process_dwg` with `skip_compliance=True` and then the LangGraph flow, and the flow re-read the DWG
from scratch, so every finding came from text annotations plus certificate OCR. Nothing read
`relation_graph.json` except a download button and the raw-artifact route. The flow was never given
the job dir, even though `process_dwg` finishes first and leaves every artifact on disk.

Before designing, measured what the geometry could actually support, because the obvious plan —
re-enable `compliance/engine.py` and merge both reports — turned out to be actively harmful. Run
against job `c2d1b079`'s real `building_knowledge_model.json` it produces **501 evaluations, 255
FAILED**, essentially all spurious: `R-DOOR-MIN-WIDTH` fails 160 times because DOOR entities are
individual primitives of door *symbols* (median bbox long side 76.6 mm, 963 of them), 
`R-EMERGENCY-EXIT-PRESENCE` fails 95 times because room→door attribution is empty (the spatial model
warns 1515 of 2339 openings matched no wall), `R-ACCESSIBILITY-CLEARANCE` "passes" 199 times at the
`99999.0` no-obstacles sentinel, and `R-CORRIDOR-MIN-WIDTH` is N/A because polygonized rooms have no
labels. Merging that would flip CONDITIONAL to NON_COMPLIANT on fabricated failures. Also verified
that room labels cannot be joined to room geometry at all today: `cad_model.json`'s 2,748 text labels
all carry `position: [0, 0]` (the same entities have correct `insert` coordinates in
`dxf_semantic.json`) and `entity_registry.json` contains no text; and point-in-polygon of all 13
tenancy labels against all 102 room polygons yields zero hits, because the polygonizer finds slivers
and toilet-sized faces rather than the 50–57 m² shops.

What *is* solid is the plot layer. The sample drawing has a layer literally named `plot` holding 8
copies of a 30.000 × 21.500 m = 645.00 m² rectangle — matching the certificate's `area_sqm: 645.0`
and `dimensions_m {front: 30.0, side: 21.5}` exactly, from a completely independent source — plus 10
building-outline polygons nested inside them. Built `design/site_geometry.py` to measure them
(shapely, already a dependency), reconciling the plot polygon against the certificate before adopting
it, and pairing it with the building outline by largest intersection area rather than strict
containment: on this drawing the outline deliberately oversails the front boundary and touches two
others, so strict containment finds nothing. Agreement across the 8 views is reported as a confidence
signal (built-up area 499.5–518.64 m², a 3.7% spread).

Wired it in as a new `measure_site` node between `extract_rules` and `evaluate` — after the rules,
because the certificate is what the polygon is reconciled against — fed by a new optional
`extraction_dir` on `run_flow`, passed as `job_dir` from `api/routes.py::_run_compliance_flow` and as
`--extraction-dir` on the CLI. `warnings` stays single-writer so the DAG still needs no channel
reducer; `measure_site`'s caveats are folded into the manifest from the `SiteGeometry` instead.

Rule changes in `compliance/plot_engine.py`, all with the previous annotation path preserved as
fallback: `R-PLOT-SETBACK` now reports measured clear distance per plot edge at 0.85 confidence,
`R-PLOT-COVERAGE` reports measured built-up area and percentage, and a new 8th rule
`R-PLOT-AREA-CORROBORATION` cross-checks the drawing against the certificate (which catches a real
failure mode — a DWG embeds the neighbours' certificates too, so OCR can pair the wrong one).
**The headline result: the setback rule flips from PASSED (0.6, "verify manually") to FAILED (0.85).**
The 24 SETBACK callouts are modally 3 m, but measured clearances are 3.000 / 0.000 / 0.000 / 1.930 m
against a required 3.0 m side/rear. Because the conditions exempt the road frontage and geometry
cannot say which edge that is, the rule exempts the single most favourable edge and tests the rest —
so the failure holds under every possible assignment. Per the user's decision, the certificate's
"Adjacent to the neighboring plot" condition is quoted in the recommendation but not applied
automatically; matching it requires both a proximity word and a boundary word, since matching either
alone pulls in "…(QR Code attached)" and "matches the adjacent building in… architectural style".

Also fixed two latent bugs this surfaced, both dropping numbers silently, both pre-existing and both
only visible once there were real measurements to lose. `report/pdf.py` picked evidence values by
`or`-chaining, which drops a measured clearance of `0.0` — exactly the finding most worth showing;
replaced with a presence check. And `rag/chunker.py::_chunk_compliance` read only `engine.py`'s
millimetre `measured`/`required` keys, so every `plot_engine.py` finding reached the retriever as a
bare status with no number attached — the chat assistant could not quote a setback or coverage figure
the report already had; it now also reads `observed_m`/`required_m` and `observed_pct`, covered by a
new `tests/test_rag_chunker_compliance.py`. The PDF gains a "Measured from the drawing's geometry"
block and a method note that distinguishes measured from annotation-derived findings.

Verified end to end by running the real graph twice on job `c2d1b079`'s DWG: with `--extraction-dir`
(NON_COMPLIANT, setback FAILED at 85%, coverage 80.41%, corroboration PASSED at 95%, writes
`site_geometry.json`) and without (CONDITIONAL, unchanged 0.6-confidence behaviour, no
`site_geometry.json`). Suite **231 passed / 1 skipped**, up from 179 — new
`tests/test_site_geometry.py` (19), `tests/test_plot_engine.py` (22, the file did not exist before)
and `tests/test_rag_chunker_compliance.py` (7), plus 4 flow-wiring tests.

Updated `wiki/pipeline.md` (§0 `measure_site`, §4 rewritten with both engines, the geometry-backed
rules, and the two measured blockers), `wiki/architecture.md` (job artifacts — `site_geometry.json`),
`wiki/project-status.md` (new "Verified directly against code (2026-07-29)" section and a rewritten
next-check section giving the dependency order for going further), and `wiki/index.md` (top banner).

## [2026-07-29] lint | Wasted-work audit: cad_model.json was 2.8 GB, 2.1 GB of it a bug

Prompted by "are there any useless processings done in the pipeline? anything which have no
contribution to the compliance report?" Mapped every artifact to its actual readers and measured
sizes and timings on job `c2d1b079` (7 MB DWG, 137.4 s recorded, ~3.0 GB of artifacts).

The dominant finding was not a design choice but a bug. `cad_model.json` was **2,831 MB**, of which
**2,148 MB (76%)** was `documents[].topology.wall_relationships` holding **12,382,776** entries —
exactly C(4977,2), the complete pairwise matrix of the drawing's 4,977 walls — every one recorded as
`"connected"` with evidence `"shared_endpoint"`. Root cause: `cad/entities.py`'s `Wall.to_dict()`
emits `start`/`end` at the top level, while `cad/topology.py::analyse_topology` read
`w.get("geometry")` then `geo.get("start", [0.0, 0.0])`. With no `geometry` key every wall collapsed
to a zero-length segment at the origin, which explains all four observed symptoms simultaneously:
every pair "connected" (`_snapped([0,0],[0,0])` is always true), the SpatialIndex broad-phase inert
(every wall's bounds identical), `parallel_wall_count` and `perpendicular_wall_count` both 0 (a
zero-length segment has no angle), and `opening_candidates` 0 (the `pt != [0.0, 0.0]` guard
discarded every endpoint). Confirmed on a closed square: as production calls it, all 6 pairs come
back "connected"; with the geometry key, the correct 4 connected + 4 perpendicular.

Fixing the key alone crashes, which is why this survived: wall points are 3D `[x, y, z]` and
`spatial.bounds.bounds_from_point` unpacks a 2-tuple, so the endpoint-gap loop had **never executed
on real data** and raised the moment real points reached it. Fixed together — `_wall_endpoints`
accepts either dict shape, `_xy` truncates to the plane (rather than loosening `bounds_from_point`,
whose 2-tuple contract its other callers rely on), and walls with unreadable geometry are dropped
instead of defaulted to the origin. `tests/test_cad.py`'s fixture had emitted *both* dict shapes
with 2D points — a shape nothing in the pipeline produces — so the tests passed while production was
broken; it now emits exactly `Wall.to_dict()`'s, in 3D, with regression tests for the all-pairs
case, the 3D crash, opening detection, and dropped-vs-defaulted bad walls. Two of my first
expectations there were wrong and the code was right: parallel/perpendicular detection is
deliberately proximity-bounded at `nearby_distance` (500 units), and the opening window is
`(SNAP_TOLERANCE*2, SNAP_TOLERANCE*30]` = (4, 60] units. Both are now asserted as documented
behaviour rather than assumed away.

Second fix: `rag/chunker.py` parsed all 2,831 MB of `cad_model.json` to read layer names and text
labels — 0.63 MB, **0.022%** of the file — at 13.7 s and a multi-gigabyte memory spike per ingest.
(There was a visible scar from this: `_LARGE_ARTIFACTS` in `api/routes.py` excludes `cad_model` from
`extracted_info.json` because bundling it "could OOM the pipeline process" — the symptom was worked
around, the 2.1 GB underneath never traced.) `process_dwg.py` now writes a `documents[]` digest
(~10 KB) into the existing `cad_model_summary.json`, and the chunker prefers it, falling back to the
full file for jobs processed before the digest existed. Verified byte-identical chunks either way,
~1300x faster.

Left in place and documented rather than removed: `relation_graph.json` (191 MB, 783,379 edges,
15.4 s engine time) has no reader but the download button; `spatial_debug.json` (5.7 MB) has no
reader and not even a download route, but is the only place the actual room polygon coordinates
live — `building_spatial_model.json` keeps only boundary wall ids, centroid and area — so it should
be folded into the spatial model rather than deleted, since the room-labelling work needs it;
`knowledge_graph.json` is byte-identical to the copy already inside `building_knowledge_model.json`;
and `evidence_records`, `line_groups`, `room_candidates` inside `cad_model.json` have no readers.

Verified end to end with a real licensed run (`.env` loaded, so 20,230 entities, not Aspose's
1,957-entity eval mode): artifacts **3,082 MB → 301 MB (90% smaller)**, `process_dwg` **137.4 s →
28.3 s**, `cad_model.json` **2,831 MB → 51 MB**, topology now reporting 87,666 connected / 16,697
parallel / 22,601 perpendicular / 2,511 openings — and the compliance flow re-run against the
freshly generated artifacts produced an identical report. Suite **243 passed / 1 skipped** (up from
231; `tests/test_rag_chunker_compliance.py` renamed to `tests/test_rag_chunker.py` now that it
covers both halves of the chunker). Updated `wiki/pipeline.md` (new audit block at the end of
section 3), `wiki/project-status.md`, and `wiki/index.md`.

## [2026-07-29] lint | Setback review: verdict upheld, two reporting defects fixed

Prompted by "Minimum setback (side & rear) why did this FAIL after the integration? Can you double
check everything". Re-derived the finding four independent ways rather than re-reading the earlier
reasoning, and separately confirmed the drawing under test (`C:\Users\ryhan\Downloads\DWG_SAMPLE.dwg`,
sha256 `9ce4ba87145719e2…`) is byte-identical to `data/jobs/c2d1b079/input.dwg`, so every figure
quoted so far came from that file.

**The FAILED verdict is correct.** (1) The plot polygon is unambiguous: 30.000 × 21.500 m = 645.00 m²,
matching the certificate exactly. (2) The building outline is corroborated by real wall geometry, not
by a drafting artifact — measuring `A-Wall`/`WALL` entities directly gives 2.85 / 0.00 / 0.00 / 1.85 m
against the outline's 3.00 / 0.00 / 0.00 / 1.93 m. (3) The tight edge is the main façade, not a
protrusion: **91.9 m of wall length** sits closer than 2.5 m to that boundary (38 segments clustered
at 2.0 m), whereas the compliant rear edge has **zero** wall closer than 2.5 m and 119.5 m sitting at
3.0 m. (4) All 8 views agree: `3 / 0 / 0 / ~1.9–2.0` on occupied storeys, `3 / 0 / 0 / 3.0` on the
roof plans. The verdict is also robust to interpretation — exempting the frontage *and* the
adjacency-permitted side still leaves the ~1.9 m edge breaching. Why it passed before: the annotation
path took the modal of 24 SETBACK callouts (3.0 m), and the drawing does achieve 3.0 m — on the rear.

Two defects found in the new implementation, neither changing any verdict:

*Reporting.* The recommendation read "2 plot edge(s) are within 3 m" while, in the same sentence,
quoting the certificate condition permitting one of them to be on the boundary — telling a reviewer
that a deliberate party wall and a 1.1 m shortfall are the same defect. Breaches are now described in
two groups (`edges_short_of_requirement_m`, `edges_built_on_boundary`) and `observed_m` headlines the
genuine shortfall, falling back to the tightest regulated edge when there is none. Both groups still
count toward the verdict — the exemption remains a reviewer's call, per the earlier decision to take
the strict reading and not auto-apply it; only the wording changed. Verified against the case where
the *only* breach is boundary-attached: still FAILED, `observed_m` 0.0.

*Wrong view.* `site_geometry.py` asserted in a comment that "the largest built extent inside the plot
is the ground floor". It is not — on this sheet the mezzanine outline beats the ground floor by
0.64 m², and the floor-plan titles all share one coordinate inside an unplaced block, so a view
cannot be tied to a storey spatially. Greatest-extent is nonetheless the right quantity for coverage
(a mezzanine that oversails the ground floor does cover more plot), so the selection stands and the
false comment was corrected. But a *setback* binds on the tightest storey, not the largest, so
`SiteGeometry` now records `view_clearances_m` for every view and `binding_clearances_m()` returns
the most constraining one (frontage exemption applied before comparing, deterministic tie-break).
On the sample this moves the reported shortfall from 1.93 m to **1.914 m**.

Verified end to end on the real DWG: report summary byte-identical before and after (8 rules,
4 passed / 1 failed / 3 warning, NON_COMPLIANT), every rule's status and confidence unchanged — only
the setback evidence and wording differ. Suite **254 passed / 1 skipped** (up from 243). Two of the
new tests initially failed on my own wrong expectations, not the code: an obsolete assertion that
`observed_m` is 0.0 (deliberately changed), and a fixture whose "tighter" storey was larger in area
and so won coverage — corrected to a genuinely narrower one. Updated `wiki/pipeline.md` §4.

## [2026-08-03] lint | CLAUDE.md's "deleted" list was wrong for 2 of 5 root scripts

Prompted by a request to verify Obsidian/wiki notes match the current repo and that all code files
are accounted for. `CLAUDE.md` claims `analyze_data.py` and `compare_pipeline_runs.py` were deleted
2026-07-28 alongside the real W2D-era casualties (`verify_enrichment.py`, `generate_svg.py`,
`generate_index.py`, `generate_all_svgs.py`, `cad/integration.py`). They weren't — both were still
tracked in git, untouched since the 2026-07-14 initial commit. Checked, not assumed: `analyze_data.py`
read `../output/cad_model.json` (the `output/` directory is long gone, confirmed nothing else
references it) and `compare_pipeline_runs.py` (108 lines) was a superseded duplicate of the real,
documented determinism tool `backend_python/pipeline/compare.py` (253 lines, invoked as
`python -m pipeline.compare` per the Obsidian vault note and this repo's own history). Both genuinely
dead; deleted now (`git rm`).

The other three similarly-named root scripts CLAUDE.md's phrasing could be misread to include —
`build_cad_model.py`, `build_relationships.py`, `analyze_unknowns.py` — are NOT dead: they're live
standalone CLI wrappers around real, tested, currently-imported code (`cad.knowledge.KnowledgeBuilder`,
`cad.unknowns.analyze_unknowns`, the latter also exercised directly by `tests/test_phase135.py`), and
are documented as current tooling in both `backend_python/README.md` and `wiki/pipeline.md` §3.
Confirmed by import-checking each and grepping for references before touching anything. `CLAUDE.md`
updated to name only the five genuinely-deleted files and to flag the three lookalikes explicitly so
this isn't miscategorized again.

Separately, `backend_python/README.md`'s "Primary Architecture (Current)" section still described the
DWF→CloudConvert→ezdxf pipeline and listed `conversion/`, `dwfx/`, `extractor/` as live directories —
all three are deleted (confirmed via `git ls-files`, only stale local `__pycache__` remains on disk).
Rewritten for the DWG/Aspose architecture in the same pass, matching `wiki/pipeline.md`. The
Obsidian vault note (`IDCT/Projects/DWF-Compliance-System.md`) had the same staleness (last updated
2026-07-28, correction banners bolted onto a body still describing the deleted architecture) and was
also rewritten from scratch against current code.

## [2026-08-03] ingest | Unit schedule was wrong in three ways, and the chat quoted all of them

Read `design/annotations.py`, `design/dwg_reader.py`, `rag/chunker.py`, `rag/retriever.py`,
`rag/generator.py`, `compliance/plot_engine.py`, `knowledge/builder.py`, `spatial/rooms.py`, and job
`a8b4d1b8`'s artifacts, then re-read the sample DWG through Aspose to check the text layer directly
and re-queried the live Weaviate index (under a scratch job id, deleted afterwards) to see what the
assistant actually answers.

Three defects fixed, all in the layer that reads a fact off neighbouring text, all the same shape: a
rule that always produces an answer where the drawing states none. Unit storeys were inferred from
the lowest floor word in the owning block, which on a sheet drawn in model space means every unit
lands on the ground floor -- `MEZZANINE-01..04` included. `AREA=` callouts were assigned by nearest
label with no exclusivity, so with 8 callouts for 10 units two units were handed a neighbour's area
and `total_unit_area_sqm` was inflated from 306.79 m2 to 377.38 m2, on the PDF as well as in chat.
And `_chunk_compliance` read only the measured evidence conventions, so six of the eight findings
reached the retriever with every number stripped out -- the assistant answered "the plot area is not
specified in the context" from a report that states 645 m2 twice. Details, measurements and the
residual `STUDIO` caveat in `[[pipeline]]` section 4; `[[index]]`'s banner updated.

Corrected the stale `10 units / 377.38 m2` figure where it was cited as the *right* answer for the
placed-geometry fix (`[[pipeline]]` section 0, `design/dwg_reader.py`, `tests/test_dwg_reader_scope.py`)
-- that fix's claim (10 units, not 32) still holds; only the area changed. Earlier log entries keep
377.38 as written: they record what was believed at the time.

Not fixed, and still open (found in the same pass, reported but out of scope): `knowledge/builder.py`
reads `page_raw.get("entities")` where `page_semantic.json` stores `entity_ids`, so every `[page]`
chunk says "approximately 0 entities"; `spatial/rooms.py::detect_openings` does no deduplication
despite `[[pipeline]]` section 4 describing it as deduplicated, so the assistant reports 813 doors
for a ten-unit building; `rag/retriever.py`'s always-include `fetch_objects` passes no `limit` and
`unit` is not among the always-included types, so "list every unit" returned 7 of 10 without
flagging it.

## [2026-08-05] ingest | Per-storey artifact slices, so a wrong count can be narrowed to a floor

Read `design/site_geometry.py`, `design/depiction.py`, `design/annotations.py`, `api/routes.py`,
`frontend/src/App.jsx`, `frontend/src/components/DownloadableFiles.jsx`/`ScanDetail.jsx`, and job
`audit1`'s artifacts, then measured the new partition against that job end to end.

Added `backend_python/floors/` (`partition.py`), written after the compliance flow: it slices
`dxf_semantic.json`, `cad_model.json`, `building_spatial_model.json`/`spatial_debug.json`,
`design.json` and `compliance_report.json` into `data/jobs/{job_id}/floors/{floor}/`, one directory
per drawn storey, plus a per-floor `summary.json` and `labels.json`. A floor is a plan-view box, so
this reuses the storeys `site_geometry`/`depiction` already find rather than deriving a second set.
Served by three new endpoints and rendered by `frontend/src/components/FloorExplorer.jsx` on the
dashboard and in Documents -> a past scan. Detail in `[[pipeline]]` section 6.

Three things the implementation had to get right and one thing it found. Storey names must come
from `design.json`, not `site_geometry.json` -- site geometry is written before `apply_depiction`'s
elimination step, so on the sample it is missing the first floor entirely and 7,474 entities would
land in an unnamed `view-NN` bucket. `SiteGeometry` gained `plan_views` because the join it
performs did not previously exist anywhere: `view_clearances_m` is ordered by plot entity id while
the boxes are ordered left to right, so any consumer pairing them by position would attribute one
storey's setback to another; `view_clearances_m` itself is untouched and no verdict moved. And a
bare position of exactly `[0, 0]` is now read as "no position recorded" rather than a coordinate --
a test with a plan view covering the origin showed `cad_model.json`'s text labels (all 2,715 of
them, positioned at `[0, 0]` per the known upstream gap) being attributed to that storey, which is
a far worse answer than "unplaced" and much harder to notice.

Verified on `audit1`: 9 entries (ground/mezzanine/first, five unnamed plan views, unassigned), 1.4 s,
partition lossless per artifact list, rooms 6+7+3+2+1+2+0+1+7 = 29 and openings 19+24+40+2+3 = 88
matching the whole-job totals exactly, units 5 ground / 5 mezzanine matching `design.json`, and the
mezzanine's 3 KITCHEN labels matching `dwellings_by_floor.mezzanine`. Suite 466 -> 499 passed / 1
skipped (`tests/test_floor_partition.py`, `tests/test_api_floors.py`).

Not done, deliberately: existing jobs are not backfilled -- floors are written by the pipeline for
new uploads only, so the runs already in `data/jobs/` show the "no floor breakdown" reason until
reprocessed. `relation_graph.json` is not sliced (no floor meaning, and 150 MB on this job).
