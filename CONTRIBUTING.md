# Contributing to DWF Compliance System

> For architecture and current status, see [wiki/index.md](wiki/index.md) — keep it in sync when you
> land a change that affects pipeline stages, endpoints, or known issues (see that page's own
> ingest/query/lint workflow at the top of `CLAUDE.md`).

## Development Workflow

1. Create a feature branch: `git checkout -b feature/your-feature`
2. Make changes to the relevant subsystem (`api/`, `backend_python/`, `frontend/`) — note that
   `backend_python/{dwfx,extractor,conversion,examples,fallback}/` and the repo-root
   `dwf_extractor_cpp/` no longer exist (deleted 2026-08-03, confirmed dead: zero live imports);
   don't recreate them. `backend_python/build_cad_model.py`, `build_relationships.py`, and
   `pipeline/` are standalone CLI tools, not dead despite not being imported by `process_dwg.py` —
   see `backend_python/README.md`.
3. Run tests and linters
4. If spatial/relation engine changes were made, run determinism validation
5. Submit pull request with clear description of changes

## Deterministic Testing for Spatial/Relation Engine Changes

Any changes to room/opening detection, relation detection, or entity normalization must maintain
**determinism**: running the pipeline twice on the same DWG should produce identical results.

### Before Submitting a PR:

`pipeline.determinism` is a library (`RunManifest`, `write_manifest`, `load_manifest`,
`create_manifest_from_report`), not a CLI — build a manifest from your own run's output and save
it, as shown here and in the root `README.md`. `pipeline.compare` *is* a CLI, invoked via `-m`.

1. **Record a canonical run** on a test document, then save its manifest:

```bash
cd backend_python
export DWG_SPATIAL_INDEX_BACKEND=grid  # Use same backend as CI
export DWG_NORMALIZE_WORKERS=1
python -c "
from pipeline.determinism import create_manifest_from_report, write_manifest
import json
report = json.load(open('../data/jobs/<job_id>/processing_report.json'))
manifest = create_manifest_from_report(
    run_id='before_change',
    normalized_page_count=len(report.get('entity_counts_per_page', {})),
    entity_counts_per_page=report.get('entity_counts_per_page', {}),
    relation_benchmarks=report.get('relation_benchmarks'),
)
write_manifest(manifest, '/tmp/manifest_before_change.json')
"
```

2. **Make your changes** to the relation engine or normalizer

3. **Run the pipeline again** on the same test document (clear cache first) and repeat step 1
   against the new job directory, writing `/tmp/manifest_after_change.json`:

```bash
rm -rf ../data/jobs/*_temp
rm -rf ../data/test_*
```

4. **Compare the runs**:

```bash
python -m pipeline.compare \
  --manifest /tmp/manifest_before_change.json \
  --current-run /tmp/manifest_after_change.json
```

Expected output: **All fields identical** (0 differences)

If differences appear:
- Check if they're expected (e.g., performance improvements shouldn't change output)
- Check if they're non-deterministic (random seeds, dict ordering) vs. algorithmic bugs
- Debug using the comparison report

### Edge Cases to Watch

- **Dict iteration**: Always sort keys before iteration (`sorted(dict.keys())`)
- **Set iteration**: Convert to list, sort, then iterate (`sorted(set_var)`)
- **Float comparisons**: Use epsilon-tolerant equality for geometry (e.g., `abs(a - b) < 1e-9`)
- **UUID generation**: Ensure using UUID5 with stable seeds, never UUID4 for entity IDs
- **File I/O**: Sorted JSON output (via json.dumps(..., sort_keys=True))

## Code Quality Standards

### Python

- **Linting**: `flake8 . --max-line-length=120`
- **Type hints**: All public functions should have type annotations
- **Type checking**: `mypy . --ignore-missing-imports`
- **Docstrings**: Classes and public methods require docstrings

Example:

```python
def apply_relationships(page_geometry: PageGeometry) -> NormalizedPageGeometry:
    """
    Apply relation detection to a page's geometry.
    
    Uses the relation engine to detect CONNECTED, INTERSECTS, PARALLEL,
    PERPENDICULAR, NEAR, OVERLAPS, and CONTAINS relationships between entities.
    
    Args:
        page_geometry: Normalized geometry for a single page.
    
    Returns:
        NormalizedPageGeometry with bidirectional relationship lists populated.
    
    Raises:
        ValueError: If spatial index backend is unavailable.
    """
    ...
```

### Frontend

- **Linting**: `npm run lint`
- **Formatting**: `npm run format`
- **Testing**: `npm run test`
- **Build**: `npm run build` (no errors allowed)

## Testing Standards

### Unit Tests

- All new functions should have corresponding unit tests
- Aim for >80% code coverage in `backend_python/tests/`
- Use pytest fixtures for common test data
- Cover the topology your fix actually needs to handle, not just the simplest case — GitHub issue #5
  (room detection undercounting rooms ~7x) went unnoticed because the only room-detection fixture was
  a single isolated rectangle, the one shape where the buggy algorithm happened to be correct; there
  was no coverage for two rooms sharing a wall

### Integration Tests

- Test end-to-end pipeline with canonical test documents
- Verify JSON output structure and required fields
- Include performance baseline (execution time should be logged)

### Determinism Validation

- For any algorithm changes, validate with the comparison tool
- Run against both small and complex test documents
- Log both grid and rtree backend performance for spatial index changes

## Commit Message Guidelines

Use the format:

```
[COMPONENT] Short description (50 chars max)

Longer explanation if needed. Reference issues with #123.

- Bullet point 1
- Bullet point 2

Impact: Determinism validated | Performance +15% | Fixes #42
```

Example:

```
[relations] Add edge precondition caching

Relations with the same source/target pair are skipped on second evaluation.
Reduces redundant geometry checks on dense pages.

- Cache key: (source_id, target_id)
- Evicted on page boundary
- Benchmark: 372s → 187s on 7723-entity page

Impact: Determinism validated | Performance +50% | Fixes #156
```

## Performance Expectations

### Relation Engine

- **Small page** (< 500 entities): < 1s
- **Medium page** (500-2000 entities): 1-5s
- **Large page** (2000-8000 entities): 5-60s
- **Benchmark regression**: Changes to relation checks should not increase candidate count or evaluation time by >10%

### Normalization

- **Per-page with single worker**: Linear in entity count
- **Typical rate**: 50-200 entities/second depending on geometry complexity
- **Memory**: < 1 GB for pages with <10k entities

## Release Checklist

Before cutting a release:

- [ ] All tests passing
- [ ] No linting errors
- [ ] Determinism validation passed on canonical test set
- [ ] README updated with new features
- [ ] `wiki/*.md` updated for any architecture/endpoint/known-issue change (see `CLAUDE.md`)
- [ ] Version bump in frontend `package.json`
- [ ] Build succeeds for both Python and Node.js environments

## Questions or Issues?

See [SETUP.md](SETUP.md) for environment setup help.

Review `backend_python/flow/README.md` for the compliance-flow architecture, and `wiki/index.md` for synthesized project context.

See [wiki/index.md](wiki/index.md) for synthesized project history and architecture context.
