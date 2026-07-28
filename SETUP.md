# DWF Compliance System - Setup Guide

> For architecture and current status, see [wiki/index.md](wiki/index.md). This page covers
> installation/config only.

## Prerequisites

- Python 3.10+
- Node.js 18+
- Git
- A Supabase project (auth + persistence) — ask a teammate for the shared project's URL/keys, or
  create your own for local dev
- A Weaviate Cloud cluster + OpenAI API key (RAG chat) — optional, chat is disabled without them
- rtree (optional, for faster spatial indexing)

## Backend Setup

### 1. Python Virtual Environment

```bash
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On macOS/Linux:
source .venv/bin/activate
```

### 2. Install Backend Dependencies

Dependencies live in a single root `requirements.txt` (covers `api/`, `backend_python/`, and the
`backend_python/flow/` pipeline). `run_backend.py` installs/updates them automatically on every
start, or install manually:

```bash
pip install -r requirements.txt
```

### 3. Environment Configuration

Copy `.env.example` to `.env` in the project root and fill in real values:

```env
# Aspose.CAD (DWG parsing) — optional; works in evaluation mode without a license
ASPOSE_CAD_LICENSE_PATH=

# Supabase — required for auth (api/auth.py verifies JWTs against SUPABASE_URL) and for
# account-wide persistence (api/db.py, service_role key, NOT anon)
SUPABASE_URL=
SUPABASE_SERVICE_ROLE_KEY=
DWF_JOB_TTL_HOURS=24

# RAG — OpenAI for embeddings/generation, Weaviate Cloud for the vector store
OPENAI_API_KEY=
WEAVIATE_URL=
WEAVIATE_API_KEY=

# Pipeline overrides
DWF_DOMAIN_PROFILE=building
DWF_SPATIAL_INDEX_BACKEND=auto
DWF_NORMALIZE_WORKERS=1

# Only needed for the separate backend_python/flow/ CloudConvert+Gemini pipeline
CLOUDCONVERT_API_KEY=
GOOGLE_API_KEY=
```

Missing `SUPABASE_SERVICE_ROLE_KEY` doesn't error — `api/db.py` silently falls back to
filesystem-only behavior (no persistence, no chat history across sessions). Missing
`OPENAI_API_KEY`/`WEAVIATE_URL`/`WEAVIATE_API_KEY` disables RAG chat but the rest of the pipeline
still works.

### 4. Run Backend Tests

```bash
cd backend_python
export PYTHONPATH=.
python -m pytest tests/ -v
```

## Frontend Setup

### 1. Install Dependencies

```bash
cd frontend
npm install
```

### 2. Environment Configuration

Copy `frontend/.env.example` to `frontend/.env`:

```env
VITE_SUPABASE_URL=
VITE_SUPABASE_ANON_KEY=
```

Must point at the same Supabase project as the backend's `SUPABASE_URL` so JWTs verify correctly.

### 3. Development Server

```bash
npm run dev
```

Access the UI at http://localhost:3000

## API Server

### Start the Backend API

```bash
python run_backend.py
```

This installs/updates dependencies from `requirements.txt`, starts a small static FAQ page server
(`scripts/faq_server.py`, http://localhost:8001), and starts uvicorn. Any extra args pass through
to uvicorn (e.g. `python run_backend.py --port 8080`). To skip the dependency install step:

```bash
python run_backend.py --no-install
```

Or run uvicorn directly:

```bash
python -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload
```

The API is available at http://localhost:8000. Interactive docs at http://localhost:8000/docs

## Deterministic Testing

### Record a Canonical Run

To create a baseline run with full reproducibility tracking:

```bash
cd backend_python
python -m pipeline.determinism record \
  --input ../data/sample.dwg \
  --output-manifest ../data/canonical_run.json \
  --backend grid
```

This writes a manifest containing:
- Input hash
- All configuration parameters
- Per-page entity counts and candidate pair counts
- Relation engine benchmarks
- Output artifact hashes

### Compare Against Canonical

```bash
cd backend_python
python -m pipeline.compare \
  --manifest ../data/canonical_run.json \
  --current-job-dir ../data/jobs/latest_job_id \
  --output ../data/comparison_report.json
```

This produces a detailed diff report showing:
- Parsing differences (if any)
- Normalization output divergence (if any)
- Relation graph differences
- Runtime variance
- Backend used

### Run All Tests

```bash
cd backend_python
python -m pytest tests/ -v --tb=short
```

164 passed, 0 failed as of 2026-07-28 — see [wiki/project-status.md](wiki/project-status.md) for the
most recent verified count.

### Lint and Type Check

```bash
cd backend_python
flake8 . --max-line-length=120
mypy . --ignore-missing-imports
```

## Troubleshooting

### Chat / persistence silently not working

- `POST /chat/{job_id}` returns 503 → RAG isn't configured or hasn't finished ingesting; check
  `GET /rag/status/{job_id}`, then confirm `OPENAI_API_KEY`/`WEAVIATE_URL`/`WEAVIATE_API_KEY` are set
- `GET /jobs` or `/chat/{job_id}/history` returns empty even after real usage → most likely
  `SUPABASE_SERVICE_ROLE_KEY` isn't set in your `.env` (this is per-teammate, not a one-time setup —
  each person running the backend needs their own copy from the Supabase dashboard). No error is
  raised; `api/db.py` just no-ops.

### Supabase Authentication Fails

- Verify `SUPABASE_URL` (backend) and `VITE_SUPABASE_URL`/`VITE_SUPABASE_ANON_KEY` (frontend) point
  at the same project
- Confirm the key in `SUPABASE_SERVICE_ROLE_KEY` is the `service_role` key, not `anon` — using `anon`
  there will fail persistence writes silently or hit RLS

### Spatial Index Performance

- If relation detection is slow, install rtree: `pip install rtree`
- Set `DWF_SPATIAL_INDEX_BACKEND=rtree` to enable it
- Grid backend is slower but has no external dependencies

### Windows File Access Errors

- May occur if job status/event files are held by another process
- Retry the operation or wait a moment before resubmitting

## Next Steps

See [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) for API usage examples.

See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidelines and deterministic testing practices.

See [wiki/index.md](wiki/index.md) for the maintained architecture/status knowledge base.
