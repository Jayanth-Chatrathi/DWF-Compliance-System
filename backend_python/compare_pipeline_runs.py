"""Compare two pipeline runs for deterministic equivalence."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple


def _load_manifest(path: Path) -> Dict[str, Any]:
    if path.is_dir():
        path = path / "run_manifest.json"
    if not path.exists():
        raise FileNotFoundError(f"Run manifest not found: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Invalid run manifest: {path}")
    return payload


def _compare_mapping(label: str, left: Dict[str, Any], right: Dict[str, Any], diffs: List[str]) -> None:
    left_keys = set(left.keys())
    right_keys = set(right.keys())
    for key in sorted(left_keys - right_keys):
        diffs.append(f"{label}: only in left -> {key}")
    for key in sorted(right_keys - left_keys):
        diffs.append(f"{label}: only in right -> {key}")
    for key in sorted(left_keys & right_keys):
        if left[key] != right[key]:
            diffs.append(f"{label}: {key} differs")


def compare_manifests(left: Dict[str, Any], right: Dict[str, Any]) -> List[str]:
    diffs: List[str] = []

    if left.get("conversion_status") != right.get("conversion_status"):
        diffs.append("conversion_status differs")
    if left.get("entity_counts") != right.get("entity_counts"):
        diffs.append("entity_counts differ")
    if left.get("errors") != right.get("errors"):
        diffs.append("errors differ")
    if left.get("warnings") != right.get("warnings"):
        diffs.append("warnings differ")

    _compare_mapping(
        "runtime_settings",
        dict(left.get("runtime_settings") or {}),
        dict(right.get("runtime_settings") or {}),
        diffs,
    )
    _compare_mapping(
        "segmented_pages",
        dict(left.get("segmented_pages") or {}),
        dict(right.get("segmented_pages") or {}),
        diffs,
    )
    _compare_mapping(
        "normalized_pages",
        dict(left.get("normalized_pages") or {}),
        dict(right.get("normalized_pages") or {}),
        diffs,
    )

    left_artifacts = dict(left.get("artifacts") or {})
    right_artifacts = dict(right.get("artifacts") or {})
    common_artifacts = sorted(set(left_artifacts.keys()) & set(right_artifacts.keys()))
    for name in common_artifacts:
        left_hash = (left_artifacts.get(name) or {}).get("sha256")
        right_hash = (right_artifacts.get(name) or {}).get("sha256")
        if left_hash != right_hash:
            diffs.append(f"artifact hash differs: {name}")

    for name in sorted(set(left_artifacts.keys()) - set(right_artifacts.keys())):
        diffs.append(f"artifact only in left: {name}")
    for name in sorted(set(right_artifacts.keys()) - set(left_artifacts.keys())):
        diffs.append(f"artifact only in right: {name}")

    return diffs


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare two pipeline run manifests or job directories.")
    parser.add_argument("left", help="Left job directory or run_manifest.json path")
    parser.add_argument("right", help="Right job directory or run_manifest.json path")
    args = parser.parse_args()

    try:
        left_manifest = _load_manifest(Path(args.left))
        right_manifest = _load_manifest(Path(args.right))
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    diffs = compare_manifests(left_manifest, right_manifest)
    if not diffs:
        print("Runs are equivalent based on manifest settings and artifact hashes.")
        return 0

    print("Runs differ:")
    for diff in diffs:
        print(f"- {diff}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
