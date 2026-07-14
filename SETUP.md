# DWF Compliance System - Setup Guide

## Prerequisites

- Python 3.11+
- Node.js 18+
- Git
- CMake 3.20+ (for C++ DXF extraction, optional)
- ezdxf 1.3+
- rtree (optional, for faster spatial indexing)

## Backend Setup

### 1. Python Virtual Environment

```bash
cd backend_python
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On macOS/Linux:
source .venv/bin/activate
```

### 2. Install Backend Dependencies

```bash
pip install -r requirements.txt
```

### 3. Environment Configuration

Create a `.env` file in the project root:

```env
CLOUDCONVERT_API_KEY=your_api_key_here
CLOUDCONVERT_ENDPOINT=https://api.cloudconvert.com/v2
DWF_SPATIAL_INDEX_BACKEND=auto
DWF_NORMALIZE_WORKERS=1
```

- `CLOUDCONVERT_API_KEY`: Required for DWF to DXF conversion. Get from https://cloudconvert.com/api
- `DWF_SPATIAL_INDEX_BACKEND`: auto/grid/rtree (grid is safer, rtree is faster if available)
- `DWF_NORMALIZE_WORKERS`: 1 (default, safe); set higher for parallel page normalization

### 4. Run Backend Tests

```bash
cd backend_python
python -m pytest tests/ -v
```

## Frontend Setup

### 1. Install Dependencies

```bash
cd frontend
npm install
```

### 2. Environment Configuration

Create a `.env.local` file in the frontend directory:

```env
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

### 3. Development Server

```bash
npm run dev
```

Access the UI at http://localhost:3000

## API Server

### Start the Backend API

```bash
cd backend_python
python -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload
```

The API will be available at http://localhost:8000. Interactive docs at http://localhost:8000/docs

## Deterministic Testing

### Record a Canonical Run

To create a baseline run with full reproducibility tracking:

```bash
cd backend_python
python -m pipeline.determinism record \
  --input ../data/sample.dwf \
  --output-manifest ../data/canonical_run.json \
  --backend grid
```

This writes a manifest containing:
- DXF hash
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
- Conversion differences (if any)
- Normalization output divergence (if any)
- Relation graph differences
- Runtime variance
- Backend used

### Run All Tests

```bash
cd backend_python
python -m pytest tests/ -v --tb=short
```

### Lint and Type Check

```bash
cd backend_python
flake8 . --max-line-length=120
mypy . --ignore-missing-imports
```

## Docker (Optional)

```bash
docker build -t dwf-compliance-system .
docker run -p 8000:8000 -p 3000:3000 -e CLOUDCONVERT_API_KEY=your_key dwf-compliance-system
```

## Troubleshooting

### CloudConvert Authentication Fails

- Verify `CLOUDCONVERT_API_KEY` is set and valid
- Ensure the key is from the same environment (sandbox/live) as the endpoint
- Check CloudConvert dashboard to confirm key is active

### Spatial Index Performance

- If relation detection is slow, install rtree: `pip install rtree`
- Set `DWF_SPATIAL_INDEX_BACKEND=rtree` to enable it
- Grid backend is slower but has no external dependencies

### Windows File Access Errors

- May occur if job status/event files are held by another process
- Retry the operation or wait a moment before resubmitting

## Next Steps

See [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) for API usage examples and LangGraph workflow integration.

See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidelines and deterministic testing practices.
