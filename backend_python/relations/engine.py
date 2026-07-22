"""Indexed relation engine for Phase 18."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Set, Tuple

from spatial.bounds import Bounds
from spatial.index import SpatialIndex

from .evaluators import (
    entity_bounds,
    evaluate_connected,
    evaluate_intersects,
    evaluate_near,
    evaluate_overlaps,
    evaluate_parallel,
    evaluate_perpendicular,
)
from .graph import RelationEdge, RelationGraph


class RelationEngine:
    def __init__(
        self,
        # Geometry coordinates are rounded to 6 decimal places elsewhere in the
        # pipeline (see geometry/normalizer.py), so a tolerance of 1e-6 sits right
        # at that rounding noise floor and can miss genuinely-coincident endpoints.
        # 1e-3 keeps CONNECTED strict while staying safely above rounding error.
        endpoint_tolerance: float = 1e-3,
        angular_tolerance_deg: float = 5.0,
        nearby_distance: float = 500.0,
        spatial_index_backend: str | None = None,
    ) -> None:
        self.endpoint_tolerance = endpoint_tolerance
        self.angular_tolerance_deg = angular_tolerance_deg
        self.nearby_distance = nearby_distance
        self.spatial_index_backend = spatial_index_backend
        # Cross-call pair/edge cache, only ever populated in incremental mode (see
        # _incremental below) - within a single call it's unnecessary, since entities
        # are visited in sorted order (cand_id <= entity_id skipped below), which
        # already guarantees every pair - and therefore every edge - is evaluated at
        # most once per call regardless. It only earns its keep across repeated
        # build_graph(..., existing_graph=...) calls on the same engine instance,
        # to skip re-evaluating pairs already covered by a prior call. Left inactive
        # (the common case: a fresh engine, one-shot call, no existing_graph), these
        # never grow, which matters because a single drawing-scale call can produce
        # tens of millions of pairs/edges - paying cache overhead for that when
        # nothing will ever reuse it was enough to exhaust memory in practice.
        self._incremental = False
        self._pair_cache: Set[Tuple[str, str]] = set()

    def build_graph(self, entities: Iterable[Dict[str, Any]], existing_graph: RelationGraph | None = None) -> Tuple[RelationGraph, Dict[str, Any]]:
        return self.build_graph_with_progress(entities, existing_graph=existing_graph, progress_callback=None)

    def build_graph_with_progress(
        self,
        entities: Iterable[Dict[str, Any]],
        existing_graph: RelationGraph | None = None,
        progress_callback: Callable[[Dict[str, Any]], None] | None = None,
    ) -> Tuple[RelationGraph, Dict[str, Any]]:
        graph = existing_graph or RelationGraph()
        if existing_graph is not None:
            self._incremental = True
        started = time.perf_counter()

        entity_map: Dict[str, Dict[str, Any]] = {}
        bounds_map: Dict[str, Bounds] = {}
        index = SpatialIndex(
            cell_size=max(16.0, self.nearby_distance / 2.0),
            backend=self.spatial_index_backend,
        )

        filtered_entities = 0
        indexed_entities = 0

        for entity in entities:
            entity_id = str(entity.get("id") or "")
            if not entity_id:
                filtered_entities += 1
                continue
            bounds = entity_bounds(entity)
            if bounds is None:
                filtered_entities += 1
                continue
            entity_map[entity_id] = entity
            bounds_map[entity_id] = bounds
            index.insert(entity_id, bounds)
            indexed_entities += 1

        if progress_callback is not None:
            progress_callback(
                {
                    "phase": "index_ready",
                    "indexed_entities": indexed_entities,
                    "filtered_entities": filtered_entities,
                }
            )

        candidate_pairs = 0
        evaluated_pairs = 0
        comparisons = 0
        heartbeat_interval = 1.5
        next_heartbeat = time.perf_counter() + heartbeat_interval
        total_entities = len(entity_map)
        processed_entities = 0

        for entity_id in sorted(entity_map.keys()):
            processed_entities += 1
            query_bounds = bounds_map[entity_id].expanded(self.nearby_distance)
            for cand_id in index.intersects(query_bounds):
                if cand_id == entity_id:
                    continue
                if cand_id <= entity_id:
                    continue
                candidate_pairs += 1
                if self._incremental:
                    pair = (entity_id, cand_id)
                    if pair in self._pair_cache:
                        continue
                    self._pair_cache.add(pair)
                evaluated_pairs += 1

                a = entity_map[entity_id]
                b = entity_map[cand_id]
                a_bounds = bounds_map[entity_id]
                b_bounds = bounds_map[cand_id]

                comps_added = self._evaluate_pair(graph, a, b, a_bounds, b_bounds)
                comparisons += comps_added

            now = time.perf_counter()
            if progress_callback is not None and now >= next_heartbeat:
                elapsed = max(now - started, 1e-9)
                progress_callback(
                    {
                        "phase": "processing",
                        "processed_entities": processed_entities,
                        "total_entities": total_entities,
                        "processed_pct": round((processed_entities / max(total_entities, 1)) * 100.0, 2),
                        "candidate_pairs": candidate_pairs,
                        "evaluated_pairs": evaluated_pairs,
                        "edge_count": graph.edge_count(),
                        "pairs_per_second": round(evaluated_pairs / elapsed, 2),
                        "elapsed_seconds": round(elapsed, 2),
                    }
                )
                next_heartbeat = now + heartbeat_interval

        elapsed = time.perf_counter() - started
        benchmarks = {
            "index_backend": index.backend,
            "indexed_entities": indexed_entities,
            "filtered_entities": filtered_entities,
            "candidate_pairs": candidate_pairs,
            "evaluated_pairs": evaluated_pairs,
            "comparisons": comparisons + index.stats.comparisons,
            "index_query_count": index.stats.query_count,
            "index_query_time_seconds": round(index.stats.index_query_time_seconds, 6),
            "engine_time_seconds": round(elapsed, 6),
            "edge_count": graph.edge_count(),
        }

        if progress_callback is not None:
            progress_callback(
                {
                    "phase": "complete",
                    **benchmarks,
                }
            )

        return graph, benchmarks

    def write_graph(self, graph: RelationGraph, output_path: Path, benchmarks: Dict[str, Any]) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(graph.to_dict(benchmarks=benchmarks), indent=2), encoding="utf-8")

    def _evaluate_pair(
        self,
        graph: RelationGraph,
        a: Dict[str, Any],
        b: Dict[str, Any],
        a_bounds: Bounds,
        b_bounds: Bounds,
    ) -> int:
        a_id = str(a.get("id"))
        b_id = str(b.get("id"))
        comparisons = 0

        a_primitive = str(a.get("primitive_type") or "")
        b_primitive = str(b.get("primitive_type") or "")

        geo_a = a.get("geometry") or {}
        geo_b = b.get("geometry") or {}
        a_centroid = geo_a.get("centroid")
        b_centroid = geo_b.get("centroid")
        has_a_centroid = isinstance(a_centroid, list) and len(a_centroid) >= 2
        has_b_centroid = isinstance(b_centroid, list) and len(b_centroid) >= 2

        def _has_endpoints(entity: Dict[str, Any], primitive: str) -> bool:
            geo = entity.get("geometry") or {}
            if primitive == "LINE":
                return bool(geo.get("start") and geo.get("end"))
            if primitive in {"POLYLINE", "SPLINE"}:
                verts = geo.get("vertices") or []
                return len(verts) >= 2
            return False

        has_a_endpoints = _has_endpoints(a, a_primitive)
        has_b_endpoints = _has_endpoints(b, b_primitive)

        def _add_relation(rel_type: str, matched: bool, confidence: float, evidence: List[str]) -> None:
            if not matched:
                return
            graph.add_edge(
                RelationEdge(
                    entity_a=a_id,
                    entity_b=b_id,
                    relation_type=rel_type,
                    confidence=confidence,
                    evidence=list(evidence),
                )
            )

        # CONNECTED
        comparisons += 1
        if has_a_endpoints and has_b_endpoints:
            matched, confidence, evidence = evaluate_connected(a, b, self.endpoint_tolerance)
            _add_relation("CONNECTED", matched, confidence, evidence)

        # INTERSECTS
        comparisons += 1
        matched, confidence, evidence = evaluate_intersects(a, b, a_bounds, b_bounds)
        _add_relation("INTERSECTS", matched, confidence, evidence)

        # PARALLEL
        comparisons += 1
        if a_primitive == "LINE" and b_primitive == "LINE":
            matched, confidence, evidence = evaluate_parallel(a, b, self.angular_tolerance_deg)
            _add_relation("PARALLEL", matched, confidence, evidence)

        # PERPENDICULAR
        comparisons += 1
        if a_primitive == "LINE" and b_primitive == "LINE":
            matched, confidence, evidence = evaluate_perpendicular(a, b, self.angular_tolerance_deg)
            _add_relation("PERPENDICULAR", matched, confidence, evidence)

        # NEAR
        comparisons += 1
        if has_a_centroid and has_b_centroid:
            matched, confidence, evidence = evaluate_near(a, b, self.nearby_distance, a_bounds, b_bounds)
            _add_relation("NEAR", matched, confidence, evidence)

        # OVERLAPS
        comparisons += 1
        matched, confidence, evidence = evaluate_overlaps(a_bounds, b_bounds)
        _add_relation("OVERLAPS", matched, confidence, evidence)

        # Directional CONTAINS relation.
        if a_bounds.contains(b_bounds):
            comparisons += 1
            graph.add_edge(
                RelationEdge(
                    entity_a=a_id,
                    entity_b=b_id,
                    relation_type="CONTAINS",
                    confidence=0.85,
                    evidence=["bounding_box_contains"],
                )
            )
        elif b_bounds.contains(a_bounds):
            comparisons += 1
            graph.add_edge(
                RelationEdge(
                    entity_a=b_id,
                    entity_b=a_id,
                    relation_type="CONTAINS",
                    confidence=0.85,
                    evidence=["bounding_box_contains"],
                )
            )
        else:
            comparisons += 1

        return comparisons
