# Axiom: DWG Compliance Analyzer

End-to-end building-drawing compliance pipeline with a FastAPI backend, React frontend, DWG/DXF
normalization, spatial analysis, a RAG chat layer, and account-wide persistence.

**For full architecture, current status, and known issues, start with [wiki/index.md](wiki/index.md)**
— it's the maintained, code-verified knowledge base for this repo. This README is a quick-start
pointer, not the source of truth.

**Core pipeline (DWG-first, via Aspose.CAD):**

```
DWG → Aspose.CAD parsing → CAD model → spatial model (walls/rooms/openings)
    → knowledge model → compliance report → RAG ingestion (chat over the result)
```

There is also a second, self-contained pipeline under `backend_python/flow/`
(CloudConvert → ezdxf → Gemini guideline OCR → plot-compliance rules) for DWG/DWF plot-planning
certificates — independent of the path above, invoked separately via `run_flow.py`. See
`backend_python/flow/`'s own docs and [wiki/pipeline.md](wiki/pipeline.md) for which one a given
job actually goes through.

## Repository Layout

- `api/` - FastAPI app: routes, auth (Supabase JWT), Postgres persistence (`db.py`)
- `backend_python/` - Pipeline stages (`dwg/`, `cad/`, `spatial/`, `compliance/`), RAG (`rag/`),
  determinism tools, and tests
- `frontend/` - React + Vite web UI
- `db/migrations/` - SQL for the Supabase persistence schema (one-time, run against the shared project)
- `data/` - Local input/job working area (git-ignored, swept on a TTL once Postgres persistence is configured)
- `wiki/` - Synthesized project knowledge base (start here for project context)

## Quick Start

See [SETUP.md](SETUP.md) for complete installation and configuration.

### TL;DR

Backend (installs/updates deps from the root `requirements.txt`, then starts the API + a small FAQ
page server):
```bash
python run_backend.py
```

Frontend:
```bash
cd frontend
npm install && npm run dev
```

UI available at http://localhost:3000 | API docs at http://localhost:8000/docs | FAQ page at http://localhost:8001

## Key Features

- **DWG-native parsing** via Aspose.CAD — no external conversion service required for the main path
- **Spatial analysis**: wall-network topology, room-polygon detection (`shapely.polygonize`), door/window opening detection
- **Compliance evaluation**: rule engine against the derived spatial/knowledge model
- **RAG chat**: ask questions about a processed drawing in plain English (Weaviate + OpenAI), with a
  history sidebar to reopen past runs' conversations
- **Account-wide persistence**: compliance reports and chat history survive backend restarts (Supabase
  Postgres); raw pipeline artifacts are local scratch files with a TTL sweep
- **Deterministic Runs**: same input produces identical output (tracked via run manifest)
- **Spatial Acceleration**: Rtree or grid-based indexing for relation detection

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
# Process a DWG (via API or CLI), then save manifest with processing metadata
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

Control which index implementation is used via `DWF_SPATIAL_INDEX_BACKEND`:

- `auto` (default) - Use rtree if available, fall back to grid
- `grid` - Simple quadtree, no dependencies, stable
- `rtree` - R-tree via libspatialindex, faster on dense pages (2-10x speedup)

```bash
export DWF_SPATIAL_INDEX_BACKEND=rtree
python run_backend.py
```

For determinism validation, always use `grid` or specify explicitly in comparison baseline.

## API Endpoints

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/upload` | POST | Upload a DWG and create a job |
| `/process/{job_id}` | POST | Start processing a job |
| `/status/{job_id}` | GET | Check job status and ETA |
| `/events/{job_id}` | GET | Stream processing events (newline-delimited JSON) |
| `/results/{job_id}` | GET | Get final results and artifacts |
| `/results/{job_id}/raw/{artifact}` | GET | Download a specific raw artifact (falls back to Postgres for the compliance report once local files are swept) |
| `/jobs` | GET | List the current user's past jobs (Documents tab) |
| `/rag/status/{job_id}` | GET | RAG ingestion status for a job |
| `/chat/{job_id}` | POST | Ask a question about a processed job (auth required) |
| `/chat/{job_id}/history` | GET | Fetch a job's persisted chat history |

All routes except health/docs require a Supabase-authenticated request. See
[wiki/pipeline.md](wiki/pipeline.md) section 5 for the full list and request/response shapes, and
[INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) for usage examples.

## Job Artifacts

Each local job directory contains generated artifacts (swept on a TTL — see
[wiki/architecture.md](wiki/architecture.md) — once `compliance_report.json` is durably persisted to
Postgres):

```
data/jobs/{job_id}/
  input.dwg                          # Original input
  cad_model.json                     # Parsed/classified CAD entities per page
  building_spatial_model.json        # Wall network, detected rooms, door/window openings
  building_knowledge_model.json      # Higher-level entity abstractions
  knowledge_graph.json               # Entity adjacency (RAG lookup only, not chunked)
  compliance_report.json             # Compliance evaluation results (durably persisted)
  processing_report.json             # Timing, benchmarks, error logs
  rag_status.json                    # RAG ingestion status (not_started/ingesting/ready/failed)
  status.json                        # Current job status
  events.json                        # Processing event log
```

`data/jobs/` is git-ignored. Keep only reference fixtures you actively use.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for:
- Code quality standards (linting, type hints, determinism validation)
- Testing practices (unit tests, integration tests, determinism checks)
- PR submission guidelines and deterministic testing checklist

## Environment Configuration

Copy `.env.example` to `.env` in the project root and fill in real values (see that file for full
comments per variable):

```env
# Aspose.CAD (DWG parsing) — optional license, works in eval mode without one
ASPOSE_CAD_LICENSE_PATH=

# Supabase (auth + account-wide persistence)
SUPABASE_URL=
SUPABASE_SERVICE_ROLE_KEY=
DWF_JOB_TTL_HOURS=24

# RAG (OpenAI + Weaviate Cloud)
OPENAI_API_KEY=
WEAVIATE_URL=
WEAVIATE_API_KEY=

# Pipeline overrides
DWF_DOMAIN_PROFILE=building
DWF_SPATIAL_INDEX_BACKEND=auto

# CloudConvert (only needed for the separate backend_python/flow/ pipeline)
CLOUDCONVERT_API_KEY=
```

Also copy `frontend/.env.example` to `frontend/.env` for `VITE_SUPABASE_URL`/`VITE_SUPABASE_ANON_KEY`.

See [SETUP.md](SETUP.md#backend-setup) for details.

## Testing

```bash
cd backend_python
export PYTHONPATH=.
python -m pytest tests/ -v --tb=short
```

164 tests passing as of the last check (2026-07-28) — see [wiki/project-status.md](wiki/project-status.md).

For determinism regression testing:

```bash
python -m pytest tests/test_determinism.py -v
```

## Troubleshooting

**Slow relation detection?** Install rtree and set `DWF_SPATIAL_INDEX_BACKEND=rtree`

**Windows file errors?** Retry after a moment; temp file handling has automatic retry with exponential backoff

**Different results on re-run?** Check determinism with the compare tool and verify backend consistency

**Room/door counts look wrong on an old job?** Jobs processed before 2026-07-28 (git `a493cbe`) used a
room-detection algorithm that undercounted rooms with shared walls — reprocess the job to pick up
correct data. See [wiki/pipeline.md](wiki/pipeline.md) section 4.

See [SETUP.md](SETUP.md#troubleshooting) for more.
