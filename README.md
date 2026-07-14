# DWF Compliance Analyzer

End-to-end DWF processing pipeline with a FastAPI backend, React frontend, CAD normalization, relation detection, knowledge graph generation, and compliance evaluation.

**Core pipeline:**

```
DWF → CloudConvert/Preconverted DXF → DXF parsing → page segmentation → 
geometry normalization → relation detection → spatial model → knowledge model → compliance report
```

## Repository Layout

- `backend_python/` - Core pipeline, CAD processing, determinism tools, tests, and API
- `frontend/` - React + Vite web UI
- `dwf_extractor_cpp/` - Native C++ DXF/DWFX extraction (optional)
- `data/` - Local input/job working area (git-ignored)
- `docs/` - Documentation and archived implementation notes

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

- **Deterministic Runs**: Same input produces identical output (tracked via run manifest)
- **Spatial Acceleration**: Rtree or grid-based indexing for relation detection
- **Real-time Progress**: Live event streaming with confidence-based ETA
- **Reproducibility Tools**: Built-in comparison and validation tooling
- **Knowledge Graphs**: Entity relationships (connected, intersecting, parallel, perpendicular, near, overlaps, contains)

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
# Process DWF (via API or CLI), then save manifest with processing metadata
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

- `grid` (default) - Simple quadtree, no dependencies, stable
- `rtree` - R-tree via libspatialindex, faster on dense pages (2-10x speedup)
- `auto` - Use rtree if available, fall back to grid

```bash
export DWF_SPATIAL_INDEX_BACKEND=rtree
python -m uvicorn api.main:app
```

For determinism validation, always use `grid` or specify explicitly in comparison baseline.

## API Endpoints

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/process/{job_id}` | POST | Start processing DWF job |
| `/status/{job_id}` | GET | Check job status and ETA |
| `/events/{job_id}` | GET | Stream processing events (newline-delimited JSON) |
| `/results/{job_id}` | GET | Get final results, artifacts, and run manifest |

See [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) for request/response examples and LangGraph integration.

## Job Artifacts

Each local job directory contains generated artifacts:

```
data/jobs/{job_id}/
  input.dwf                          # Original input
  converted.dxf                      # CloudConvert output (if not preconverted)
  dxf_semantic.json                  # Parsed DXF entities
  cad_model.json                     # CAD model with pages and relationships
  entity_registry.json               # Entity ID mapping (deterministic UUIDs)
  relation_graph.json                # Per-page relation edges
  spatial_model.json                 # Normalized geometry with spatial index
  knowledge_model.json               # Higher-level entity abstractions
  compliance_report.json             # Compliance evaluation results
  processing_report.json             # Timing, benchmarks, error logs
  run_manifest.json                  # Reproducibility metadata (new)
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

Create `.env` in project root:

```env
CLOUDCONVERT_API_KEY=your_key_here
CLOUDCONVERT_ENDPOINT=https://api.cloudconvert.com/v2
DWF_SPATIAL_INDEX_BACKEND=auto
DWF_NORMALIZE_WORKERS=1
```

See [SETUP.md](SETUP.md#backend-setup) for details.

## Testing

```bash
cd backend_python
export PYTHONPATH=.
python -m pytest tests/ -v --tb=short
```

For determinism regression testing:

```bash
python -m pytest tests/test_determinism.py -v
```

## Troubleshooting

**Slow relation detection?** Install rtree and set `DWF_SPATIAL_INDEX_BACKEND=rtree`

**Windows file errors?** Retry after a moment; temp file handling has automatic retry with exponential backoff

**Different results on re-run?** Check determinism with the compare tool and verify backend consistency

See [SETUP.md](SETUP.md#troubleshooting) for more.
