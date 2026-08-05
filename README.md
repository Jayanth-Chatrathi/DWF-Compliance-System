# Axiom: DWG Compliance Analyzer

End-to-end DWG processing pipeline with a FastAPI backend, React frontend, CAD normalization,
relation detection, knowledge graph generation, and compliance evaluation.

Input is a `.dwg` and nothing else — there is no conversion step and no third-party conversion
service. Aspose.CAD reads the drawing in-process, including the municipal certificates embedded in
it as OLE objects. There is no native binary to install — everything comes from requirements.txt.

**Core pipeline** (`/upload` → CAD/knowledge model):

```
DWG → Aspose.CAD parsing → page segmentation → geometry normalization →
relation detection → spatial model → knowledge model → compliance report
```

**Compliance-report flow** (`run_flow.py`, a separate LangGraph pipeline → PDF):

```
DWG ─┬─ certificate images (embedded OLE)        → planning rules (Gemini vision)
     └─ design annotations + dimensions (Aspose.CAD) → design model
     → rule evaluation → PDF report
```

## Repository Layout

- `api/` - FastAPI server (`main.py`, `routes.py`, `auth.py`, `db.py`, `org.py`) — the HTTP layer
  that calls into `backend_python/`
- `backend_python/` - Core pipeline, CAD processing, RAG/chat, determinism tools, and tests
- `frontend/` - React + Vite web UI
- `data/` - Local input/job working area (git-ignored)
- `wiki/` - Synthesized project knowledge base (start here for project context)

## Quick Start

See [SETUP.md](SETUP.md) for complete installation and configuration.

### TL;DR

Backend:
```bash
cd backend_python
pip install -r requirements.txt
python -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload
```

Frontend:
```bash
cd frontend
npm install && npm run dev
```

UI available at http://localhost:3000 | API docs at http://localhost:8000/docs

## Key Features

- **No conversion step**: DWG is read directly; no CloudConvert, no DXF intermediate, no DWF
- **Deterministic Runs**: Same input produces identical output (tracked via run manifest)
- **Spatial Acceleration**: Rtree or grid-based indexing for relation detection
- **Real-time Progress**: Live event streaming with confidence-based ETA
- **Reproducibility Tools**: Built-in comparison and validation tooling
- **Knowledge Graphs**: Entity relationships (connected, intersecting, parallel, perpendicular, near, overlaps, contains)
- **RAG Chatbot**: Ask natural-language questions about an ingested design, with cited sources
  (Weaviate + OpenAI) — see `GET /rag/status/{job_id}` and `POST /chat/{job_id}`

## Deterministic Processing

The pipeline is **fully deterministic** when run with consistent configuration. This enables:

- **Reproducibility validation**: Compare two runs bitwise to ensure identical processing
- **Regression testing**: Detect algorithm changes that affect output
- **CI/CD integration**: Verify processed artifacts haven't changed unintentionally

### Record a canonical run:

```bash
cd backend_python
python -c "
from pipeline.determinism import RunManifest, write_manifest
# Process the DWG (via API or CLI), then save manifest with processing metadata
manifest = RunManifest(
    run_id='baseline',
    normalized_page_count=12,
    entity_counts_per_page={'page_0': 450, 'page_1': 523},
    relation_benchmarks={'engine_time_seconds': 245.3, 'candidate_pairs': 15000000}
)
write_manifest(manifest, '../data/baseline_manifest.json')
"
```

### Compare two runs:

```bash
python -m pipeline.compare \
  --manifest ../data/baseline_manifest.json \
  --current-job-dir ../data/jobs/latest_job_id
```

Outputs detailed diff report. Details in [CONTRIBUTING.md](CONTRIBUTING.md#deterministic-testing).

## Spatial Index Backend

Control which index implementation is used via `DWG_SPATIAL_INDEX_BACKEND`:

- `grid` (default) - Simple quadtree, no dependencies, stable
- `rtree` - R-tree via libspatialindex, faster on dense pages (2-10x speedup)
- `auto` - Use rtree if available, fall back to grid

```bash
export DWG_SPATIAL_INDEX_BACKEND=rtree
python -m uvicorn api.main:app
```

For determinism validation, always use `grid` or specify explicitly in comparison baseline.

## API Endpoints

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/upload` | POST | Upload a `.dwg` drawing (only `.dwg` is accepted) |
| `/process/{job_id}` | POST | Start processing the job |
| `/status/{job_id}` | GET | Check job status and ETA |
| `/events/{job_id}` | GET | Stream processing events (newline-delimited JSON) |
| `/results/{job_id}/summary` | GET | Cheap dashboard summary (entity counts, generated-file list) |
| `/results/{job_id}/raw/{artifact}` | GET | Download one generated artifact (see Job Artifacts below) |
| `/results/{job_id}/floors` | GET | Which storeys this run produced, and which files each one has. `available: false` with a `reason` when the drawing's plan views were never located (see Job Artifacts below) |
| `/results/{job_id}/floors/{floor}/{artifact}` | GET | One artifact filtered to one storey. Returns a `too_large` marker with a download link past the inline-preview limit |
| `/results/{job_id}/floors/{floor}/{artifact}/download` | GET | The same file, streamed as a download |
| `/jobs` | GET | This org's previous scans, newest first. **Only returns fully-complete runs** by default — extraction finished, a compliance report generated, and RAG ingestion succeeded; a run that dead-ended partway through is hidden here (though never deleted) so it doesn't show up as a broken entry in Documents/Chat. Pass `?include_incomplete=true` to see everything, for debugging |
| `/jobs/{job_id}/title` | PATCH | Rename a scan |

There is also a RAG/query layer: `POST /chat/{job_id}`, `GET /chat/{job_id}/history`,
`POST /query/{job_id}`, `GET /rag/status/{job_id}`.

## Job Artifacts

Each local job directory contains generated artifacts (see `api/routes.py`'s `generated_files`
map for the authoritative list — download any of them via `/results/{job_id}/raw/{key}`):

```
data/jobs/{job_id}/
  input.dwg                          # Original upload
  dxf_semantic.json                  # Parsed entities (name kept as a stable artifact contract)
  entity_registry.json               # Entity ID mapping (deterministic UUIDs)
  cad_model.json                     # CAD model with pages and relationships
  relation_graph.json                # Per-page relation edges
  semantic/page_semantic.json        # Per-page semantic breakdown
  building_spatial_model.json        # Normalized geometry with spatial index
  building_knowledge_model.json      # Higher-level building knowledge model
  knowledge_graph.json               # Entity relationship graph
  design.json                        # Compliance flow's design model (design/dwg_reader.py)
  site_geometry.json                 # Measured plot boundary/outline (setback/coverage evidence)
  compliance_report.json             # Compliance evaluation results (from flow/, may be absent
                                      # if the compliance flow failed — extraction still succeeds)
  compliance_report.pdf              # Rendered compliance report
  processing_report.json             # Timing, benchmarks, error logs
  run_manifest.json                  # Reproducibility metadata
  status.json                        # Current job status/progress (scratch, TTL-swept)
  events.json                        # Processing event log (scratch, TTL-swept)
  rag_status.json                    # RAG ingestion status/chunk count (scratch, TTL-swept —
                                      # falls back to a live Weaviate check once it's gone)
  floors/                            # The same artifacts, sliced per drawn storey
    index.json                       #   the floors this run has, and each one's files
    {floor}/summary.json             #   that storey's plan-view boxes, clearances and counts
    {floor}/dxf_semantic.json        #   \
    {floor}/cad_model.json           #    | the whole-job artifact of the same name, filtered
    {floor}/rooms.json               #    | to what the drawing draws inside that storey's plan
    {floor}/labels.json              #    | (labels.json also carries the physical count each
    {floor}/units.json               #    | label resolved to, for auditing the depiction logic)
    {floor}/compliance.json          #   /
```

`floors/` is a debugging view, written after the compliance flow because the storey plans are the
plot-boundary copies that flow reconciles against the certificate — a run with no
`site_geometry.json` has no floors, and `floors/index.json` records that as a reason rather than
an error. `{floor}` is a storey name (`ground`, `mezzanine`, ...), `view-NN` for a plan view no
label named, or `unassigned` for everything drawn outside every plan (elevations, sections, the
title block). The slices are a partition: the floors plus `unassigned` add back up to the whole
artifact, and nothing in them is recomputed. See `backend_python/floors/partition.py`.

`data/jobs/` is git-ignored and subject to a TTL sweep once durable data is captured elsewhere
(compliance report → Postgres, chunks → Weaviate) — the scratch files above disappearing doesn't
mean the job's data is gone. Keep only reference fixtures you actively use.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for:
- Code quality standards (linting, type hints, determinism validation)
- Testing practices (unit tests, integration tests, determinism checks)
- PR submission guidelines and deterministic testing checklist

## Environment Configuration

Create `.env` in project root:

Copy `.env.example` to `.env` and fill it in:

```env
GOOGLE_API_KEY=              # only for the Gemini guideline backend
GEMINI_MODEL=gemini-3.1-flash-lite
DWG_SPATIAL_INDEX_BACKEND=auto
DWG_NORMALIZE_WORKERS=1
```

The former `DWF_*` names still work but log a deprecation warning — see
`backend_python/envvars.py`. See [SETUP.md](SETUP.md#backend-setup) for the full list.

## Testing

```bash
cd backend_python
export PYTHONPATH=.
python -m pytest tests/ -v --tb=short
```

One test is skipped by default — the real-DWG integration test in `tests/test_ole_rasters.py`,
which runs only when `DWG_TEST_SAMPLE` points at an actual drawing:

```bash
DWG_TEST_SAMPLE=/path/to/drawing.dwg python -m pytest tests/test_ole_rasters.py -q
```

## Troubleshooting

**Slow relation detection?** Install rtree and set `DWG_SPATIAL_INDEX_BACKEND=rtree`

**Windows file errors?** Retry after a moment; temp file handling has automatic retry with exponential backoff

**Different results on re-run?** Check determinism with the compare tool and verify backend consistency

See [SETUP.md](SETUP.md#troubleshooting) for more.
