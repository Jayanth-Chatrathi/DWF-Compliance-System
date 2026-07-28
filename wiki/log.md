# Wiki log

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
