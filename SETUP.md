# DWG Compliance System — Setup Guide

## Prerequisites

- Python 3.11+
- Node.js 18+
- Git
- rtree (optional, for faster spatial indexing)

Everything installs from `requirements.txt` — `aspose-cad` reads the DWG (geometry, text and the
embedded certificate images) in-process, so there is no native tool to provision.

## Backend Setup

### 1. Python virtual environment

```bash
python -m venv .venv
```

Activate it — Windows: `.venv\Scripts\activate`; macOS/Linux: `source .venv/bin/activate`.

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

`requirements.txt` at the repo root is the single source of truth for both `api/` and
`backend_python/`, and `run_backend.py` installs it on every backend start.

### 3. Environment configuration

Copy `.env.example` to `.env` and fill it in. The keys that matter most:

```env
GOOGLE_API_KEY=              # only for --backend gemini; or drop it in a gitignored googleapi.txt
GEMINI_MODEL=gemini-3.1-flash-lite
DWG_SPATIAL_INDEX_BACKEND=auto
DWG_NORMALIZE_WORKERS=1
```

- `DWG_SPATIAL_INDEX_BACKEND`: `auto` / `grid` / `rtree` (grid is safer, rtree is faster if available)
- `DWG_NORMALIZE_WORKERS`: 1 (default, safe); set higher for parallel page normalization
- `DWG_ASSUMED_UNIT`: set (`mm`, `m`, `ft`, …) if a drawing is not authored in millimetres —
  DWG source units cannot be resolved through Aspose.CAD's Python API, so mm is assumed.

See `.env.example` for the full annotated list, including the Supabase settings.

### 4. Run the tests

```bash
python -m pytest tests/ -q
```

Run this from `backend_python/`. One test is skipped by default: the real-DWG integration test in
`tests/test_ole_rasters.py`, which runs only when `DWG_TEST_SAMPLE` points at an actual drawing.

## Frontend Setup

```bash
cd frontend && npm install && npm run dev
```

Create `frontend/.env.local` with `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`. The UI is served
at <http://localhost:3000>.

## API Server

```bash
python -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload
```

Run from `backend_python/`. Interactive docs at <http://localhost:8000/docs>. `POST /upload` accepts
`.dwg` files only.

## Compliance report (standalone)

The municipal compliance PDF is produced by a separate LangGraph flow, independent of the API:

```bash
python run_flow.py path/to/drawing.dwg --backend gemini -v
```

See `backend_python/flow/README.md` for the artifacts it writes and how the certificates are read
out of the DWG.

## Deterministic Testing

Record a canonical run:

```bash
python -m pipeline.determinism record --input ../data/sample.dwg --output-manifest ../data/canonical_run.json --backend grid
```

Compare a later run against it:

```bash
python -m pipeline.compare --manifest ../data/canonical_run.json --current-job-dir ../data/jobs/latest_job_id --output ../data/comparison_report.json
```

The manifest records the input hash, all configuration parameters, per-page entity and candidate-pair
counts, relation-engine benchmarks, and output artifact hashes.

### Lint and type check

```bash
flake8 . --max-line-length=120
```

```bash
mypy . --ignore-missing-imports
```

## Troubleshooting

### No planning-conditions certificate recognized

The certificates are embedded as OLE objects in the DWG. Run with `--backend gemini` to read them
live; the default `--backend cache` only reads committed extractions from `guidelines/seeded/`.

### Measurements look wrong by a factor of 1000

The drawing is probably not in millimetres. Set `DWG_ASSUMED_UNIT` (e.g. `m`) and re-run.

### Spatial index performance

If relation detection is slow, `pip install rtree` and set `DWG_SPATIAL_INDEX_BACKEND=rtree`. The
grid backend is slower but has no external dependencies.

### Windows file access errors

May occur if job status/event files are held by another process. Retry the operation or wait a moment
before resubmitting.

## Next Steps

See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidelines and deterministic testing
practices, and `wiki/index.md` for synthesized project context.
