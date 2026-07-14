"""Deterministic run manifest tracking for reproducibility validation."""

from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional


@dataclass
class RunManifest:
    """
    Metadata for a deterministic pipeline run.
    
    Captures configuration and output metrics to enable reproducibility
    validation and regression detection.
    
    Attributes:
        run_id: Unique identifier for this run (e.g., "baseline", "754a14af")
        timestamp: ISO format timestamp when run was recorded
        normalized_page_count: Number of DXF pages that were normalized
        entity_counts_per_page: Mapping of page_id to entity count (determinism validation)
        converted_dxf_hash: SHA256 hash of the CloudConvert output (for conversion stability)
        relation_benchmarks: Performance metrics from relation engine (candidate_pairs, engine_time_seconds, etc.)
        backend_config: Configuration used (spatial_index_backend, normalize_workers, etc.)
    """
    
    run_id: str
    timestamp: str
    normalized_page_count: int
    entity_counts_per_page: Dict[str, int]
    converted_dxf_hash: Optional[str] = None
    relation_benchmarks: Optional[Dict[str, Any]] = None
    backend_config: Optional[Dict[str, Any]] = None


def write_manifest(manifest: RunManifest, path: Path | str) -> None:
    """
    Write a run manifest to disk.
    
    Args:
        manifest: RunManifest dataclass instance
        path: File path to write manifest JSON
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    
    data = asdict(manifest)
    with open(path, 'w') as f:
        json.dump(data, f, indent=2, default=str)


def load_manifest(path: Path | str) -> RunManifest:
    """
    Load a run manifest from disk.
    
    Args:
        path: File path to read manifest JSON from
    
    Returns:
        Deserialized RunManifest
    
    Raises:
        FileNotFoundError: If manifest file doesn't exist
        json.JSONDecodeError: If manifest JSON is invalid
        ValueError: If manifest structure is invalid
    """
    path = Path(path)
    
    with open(path, 'r') as f:
        data = json.load(f)
    
    # Validate required fields
    required = ['run_id', 'timestamp', 'normalized_page_count', 'entity_counts_per_page']
    missing = [k for k in required if k not in data]
    if missing:
        raise ValueError(f"Manifest missing required fields: {missing}")
    
    return RunManifest(**data)


def create_manifest_from_report(
    run_id: str,
    normalized_page_count: int,
    entity_counts_per_page: Dict[str, int],
    relation_benchmarks: Optional[Dict[str, Any]] = None,
    backend_config: Optional[Dict[str, Any]] = None,
    converted_dxf_hash: Optional[str] = None,
) -> RunManifest:
    """
    Factory function to create a manifest with current timestamp.
    
    Args:
        run_id: Identifier for this run
        normalized_page_count: Number of pages processed
        entity_counts_per_page: Entity count per page (for determinism validation)
        relation_benchmarks: Optional relation engine metrics
        backend_config: Optional backend configuration used
        converted_dxf_hash: Optional hash of converted DXF file
    
    Returns:
        RunManifest instance with current ISO timestamp
    """
    return RunManifest(
        run_id=run_id,
        timestamp=datetime.utcnow().isoformat() + 'Z',
        normalized_page_count=normalized_page_count,
        entity_counts_per_page=entity_counts_per_page,
        relation_benchmarks=relation_benchmarks,
        backend_config=backend_config,
        converted_dxf_hash=converted_dxf_hash,
    )
