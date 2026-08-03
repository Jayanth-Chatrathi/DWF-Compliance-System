"""Run manifest comparison for determinism validation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from .determinism import RunManifest, load_manifest


@dataclass
class Difference:
    """A single difference between two runs."""
    
    field: str
    run1_value: Any
    run2_value: Any
    
    def __str__(self) -> str:
        return f"{self.field}: {self.run1_value!r} vs {self.run2_value!r}"


def compare_runs(
    manifest1: RunManifest,
    manifest2: RunManifest,
    strict_timestamps: bool = False,
) -> List[Difference]:
    """
    Compare two run manifests for reproducibility.
    
    Args:
        manifest1: First (baseline) run manifest
        manifest2: Second (comparison) run manifest
        strict_timestamps: If True, require identical timestamps; if False, ignore timestamp
    
    Returns:
        List of Difference objects; empty list means runs are equivalent
    """
    differences: List[Difference] = []
    
    # Compare scalar fields
    for field in ['run_id', 'normalized_page_count']:
        v1 = getattr(manifest1, field)
        v2 = getattr(manifest2, field)
        if v1 != v2:
            differences.append(Difference(field=field, run1_value=v1, run2_value=v2))
    
    # Conditionally compare timestamp
    if strict_timestamps:
        if manifest1.timestamp != manifest2.timestamp:
            differences.append(Difference(
                field='timestamp',
                run1_value=manifest1.timestamp,
                run2_value=manifest2.timestamp
            ))
    
    # Compare entity counts per page (most important for determinism)
    if manifest1.entity_counts_per_page != manifest2.entity_counts_per_page:
        differences.append(Difference(
            field='entity_counts_per_page',
            run1_value=manifest1.entity_counts_per_page,
            run2_value=manifest2.entity_counts_per_page
        ))
    
    # Compare DXF hash (if present)
    if manifest1.converted_dxf_hash and manifest2.converted_dxf_hash:
        if manifest1.converted_dxf_hash != manifest2.converted_dxf_hash:
            differences.append(Difference(
                field='converted_dxf_hash',
                run1_value=manifest1.converted_dxf_hash,
                run2_value=manifest2.converted_dxf_hash
            ))
    
    # Compare relation benchmarks if both present
    if manifest1.relation_benchmarks and manifest2.relation_benchmarks:
        b1 = manifest1.relation_benchmarks
        b2 = manifest2.relation_benchmarks
        
        # Compare candidate pair counts (determinism indicator)
        if b1.get('candidate_pairs') != b2.get('candidate_pairs'):
            differences.append(Difference(
                field='relation_benchmarks.candidate_pairs',
                run1_value=b1.get('candidate_pairs'),
                run2_value=b2.get('candidate_pairs')
            ))
        
        # Compare edge counts (determinism indicator)
        if b1.get('edge_count') != b2.get('edge_count'):
            differences.append(Difference(
                field='relation_benchmarks.edge_count',
                run1_value=b1.get('edge_count'),
                run2_value=b2.get('edge_count')
            ))
    
    # Compare backend config (for regression detection)
    if manifest1.backend_config != manifest2.backend_config:
        differences.append(Difference(
            field='backend_config',
            run1_value=manifest1.backend_config,
            run2_value=manifest2.backend_config
        ))
    
    return differences


def compare_job_to_manifest(
    manifest: RunManifest,
    job_dir: Path | str,
) -> tuple[List[Difference], Dict[str, Any]]:
    """
    Compare a job directory output against a reference manifest.
    
    Builds a manifest from job artifacts and compares it against the reference.
    
    Args:
        manifest: Reference RunManifest
        job_dir: Path to job directory containing processing artifacts
    
    Returns:
        Tuple of (differences, extracted_data) where extracted_data contains
        the entity counts and benchmarks from the job directory
    """
    job_dir = Path(job_dir)
    
    # Try to load existing manifest from job
    job_manifest_path = job_dir / 'run_manifest.json'
    if job_manifest_path.exists():
        try:
            job_manifest = load_manifest(job_manifest_path)
        except (json.JSONDecodeError, ValueError) as e:
            return [Difference('manifest_read_error', None, str(e))], {}
    else:
        # Build manifest from artifacts
        # This is a simplified version; real implementation would extract from processing_report
        entity_counts = {}
        processing_report_path = job_dir / 'processing_report.json'
        if processing_report_path.exists():
            try:
                with open(processing_report_path) as f:
                    report = json.load(f)
                    entity_counts = report.get('entity_counts_per_page', {})
                    normalized_page_count = len(entity_counts)
                    benchmarks = report.get('relation_benchmarks', {})
            except json.JSONDecodeError:
                normalized_page_count = 0
                benchmarks = {}
        else:
            normalized_page_count = 0
            benchmarks = {}
        
        job_manifest = RunManifest(
            run_id=job_dir.name,
            timestamp='unknown',
            normalized_page_count=normalized_page_count,
            entity_counts_per_page=entity_counts,
            relation_benchmarks=benchmarks,
        )
    
    differences = compare_runs(manifest, job_manifest, strict_timestamps=False)
    
    return differences, {
        'run_id': job_manifest.run_id,
        'entity_counts_per_page': job_manifest.entity_counts_per_page,
        'benchmarks': job_manifest.relation_benchmarks,
    }


if __name__ == '__main__':
    import argparse
    
    parser = argparse.ArgumentParser(
        description='Compare run manifests for determinism validation'
    )
    parser.add_argument(
        '--manifest',
        type=Path,
        required=True,
        help='Path to reference manifest.json'
    )
    parser.add_argument(
        '--current-run',
        type=Path,
        help='Path to current run manifest.json (alternative to --current-job-dir)'
    )
    parser.add_argument(
        '--current-job-dir',
        type=Path,
        help='Path to current job directory (will extract manifest from artifacts)'
    )
    parser.add_argument(
        '--output',
        type=Path,
        help='Path to write comparison report (optional)'
    )
    parser.add_argument(
        '--strict-timestamps',
        action='store_true',
        help='Require identical timestamps in comparison'
    )
    
    args = parser.parse_args()
    
    # Load reference manifest
    reference = load_manifest(args.manifest)
    print(f"Loaded reference manifest: {reference.run_id} ({reference.normalized_page_count} pages)")
    
    # Compare against current run
    if args.current_run:
        current = load_manifest(args.current_run)
        print(f"Loaded current manifest: {current.run_id} ({current.normalized_page_count} pages)")
        differences = compare_runs(reference, current, strict_timestamps=args.strict_timestamps)
        extracted = {
            'run_id': current.run_id,
            'entity_counts_per_page': current.entity_counts_per_page,
        }
    elif args.current_job_dir:
        print(f"Extracting manifest from job directory: {args.current_job_dir}")
        differences, extracted = compare_job_to_manifest(reference, args.current_job_dir)
    else:
        print("Error: Must specify either --current-run or --current-job-dir")
        exit(2)
    
    # Report results
    if differences:
        print(f"\nFound {len(differences)} difference(s):")
        for diff in differences:
            print(f"  {diff}")
        exit_code = 1
    else:
        print("\n[OK] Runs are equivalent (determinism validated)")
        exit_code = 0
    
    # Optionally write report
    if args.output:
        report = {
            'reference': {
                'run_id': reference.run_id,
                'normalized_page_count': reference.normalized_page_count,
            },
            'current': extracted,
            'differences': [
                {'field': d.field, 'expected': d.run1_value, 'actual': d.run2_value}
                for d in differences
            ],
            'status': 'identical' if exit_code == 0 else 'divergent',
        }
        with open(args.output, 'w') as f:
            json.dump(report, f, indent=2)
        print(f"\nComparison report written to: {args.output}")
    
    exit(exit_code)
