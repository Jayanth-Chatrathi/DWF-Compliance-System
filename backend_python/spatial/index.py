"""Spatial index abstraction with pluggable backend and benchmark stats."""

from __future__ import annotations
from envvars import getenv

import math
import os
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Set, Tuple

from .bounds import Bounds, bounds_from_point


@dataclass
class SpatialIndexStats:
    comparisons: int = 0
    query_count: int = 0
    index_query_time_seconds: float = 0.0

    def to_dict(self) -> Dict[str, float | int]:
        return {
            "comparisons": int(self.comparisons),
            "query_count": int(self.query_count),
            "index_query_time_seconds": round(float(self.index_query_time_seconds), 6),
        }


class SpatialIndex:
    def __init__(self, cell_size: float = 512.0, backend: str | None = None) -> None:
        self.stats = SpatialIndexStats()
        self._backend_name = "grid"
        self._backend = _GridBackend(cell_size=cell_size)
        self._entity_bounds: Dict[str, Bounds] = {}

        requested = str(backend or getenv("DWG_SPATIAL_INDEX_BACKEND", "auto")).strip().lower()
        if requested not in {"auto", "grid", "rtree"}:
            requested = "auto"

        if requested == "grid":
            return

        try:
            from rtree import index as rtree_index  # type: ignore

            self._backend_name = "rtree"
            self._backend = _RTreeBackend(rtree_index)
        except Exception:
            if requested == "rtree":
                raise RuntimeError("DWG_SPATIAL_INDEX_BACKEND=rtree requested but rtree is unavailable")
            self._backend_name = "grid"

    @property
    def backend(self) -> str:
        return self._backend_name

    def insert(self, entity_id: str, bounds: Bounds) -> None:
        self._entity_bounds[entity_id] = bounds
        self._backend.insert(entity_id, bounds)

    def remove(self, entity_id: str) -> None:
        bounds = self._entity_bounds.pop(entity_id, None)
        if bounds is None:
            return
        self._backend.remove(entity_id, bounds)

    def update(self, entity_id: str, bounds: Bounds) -> None:
        existing = self._entity_bounds.get(entity_id)
        if existing is not None:
            self._backend.remove(entity_id, existing)
        self._entity_bounds[entity_id] = bounds
        self._backend.insert(entity_id, bounds)

    def intersects(self, query_bounds: Bounds) -> List[str]:
        return self._timed_query(lambda: self._backend.intersects(query_bounds))

    def contains(self, query_bounds: Bounds) -> List[str]:
        def run() -> List[str]:
            cands = self._backend.intersects(query_bounds)
            out: List[str] = []
            for entity_id in cands:
                self.stats.comparisons += 1
                b = self._entity_bounds.get(entity_id)
                if b is not None and query_bounds.contains(b):
                    out.append(entity_id)
            return out

        return self._timed_query(run)

    def within_radius(self, center: Tuple[float, float], radius: float) -> List[str]:
        r = max(0.0, float(radius))
        query_bounds = bounds_from_point(center, r)

        def run() -> List[str]:
            cands = self._backend.intersects(query_bounds)
            out: List[str] = []
            cx, cy = center
            rr = r * r
            for entity_id in cands:
                self.stats.comparisons += 1
                b = self._entity_bounds.get(entity_id)
                if b is None:
                    continue
                px = min(max(cx, b.min_x), b.max_x)
                py = min(max(cy, b.min_y), b.max_y)
                if ((px - cx) * (px - cx) + (py - cy) * (py - cy)) <= rr:
                    out.append(entity_id)
            return out

        return self._timed_query(run)

    def nearest(self, center: Tuple[float, float], limit: int = 1) -> List[str]:
        k = max(1, int(limit))

        def run() -> List[str]:
            if self._backend_name == "rtree":
                return self._backend.nearest(center, k)

            radius = 64.0
            found: Set[str] = set()
            while len(found) < k and radius < 1_000_000.0:
                found.update(self.within_radius(center, radius))
                radius *= 2.0

            ranked = sorted(found, key=lambda eid: _distance_sq(center, self._entity_bounds[eid].center()))
            return ranked[:k]

        return self._timed_query(run)

    def _timed_query(self, fn):
        started = time.perf_counter()
        self.stats.query_count += 1
        result = fn()
        self.stats.index_query_time_seconds += time.perf_counter() - started
        return result


class _GridBackend:
    # A bounding box spanning more than this many grid cells is treated as
    # degenerate (bad units, malformed/block-expanded entity, etc) rather than
    # enumerated cell-by-cell - insert() would otherwise loop over an unbounded
    # (potentially billions-sized) range and hang the whole pipeline on a
    # single bad entity. Such entities go in a small overflow list instead,
    # checked directly (O(overflow count), not O(cells)) on every query.
    _MAX_CELLS_PER_ENTITY = 4096

    def __init__(self, cell_size: float = 512.0) -> None:
        self._cell_size = max(1.0, float(cell_size))
        self._cells: Dict[Tuple[int, int], Set[str]] = defaultdict(set)
        self._entity_cells: Dict[str, List[Tuple[int, int]]] = {}
        self._overflow: Dict[str, Bounds] = {}

    def insert(self, entity_id: str, bounds: Bounds) -> None:
        if self._cell_span(bounds) > self._MAX_CELLS_PER_ENTITY:
            self._entity_cells[entity_id] = []
            self._overflow[entity_id] = bounds
            return
        cells = list(self._cells_for(bounds))
        self._entity_cells[entity_id] = cells
        for cell in cells:
            self._cells[cell].add(entity_id)

    def remove(self, entity_id: str, bounds: Bounds) -> None:
        _ = bounds
        self._overflow.pop(entity_id, None)
        cells = self._entity_cells.pop(entity_id, [])
        for cell in cells:
            bucket = self._cells.get(cell)
            if bucket is None:
                continue
            bucket.discard(entity_id)
            if not bucket:
                self._cells.pop(cell, None)

    def intersects(self, query_bounds: Bounds) -> List[str]:
        out: Set[str] = set()
        if self._cell_span(query_bounds) > self._MAX_CELLS_PER_ENTITY:
            # The query itself is degenerate/huge (e.g. an overflow entity's own
            # expanded bbox) - fall back to a bounded scan: every normal-grid
            # entity plus every other overflow entity, checked by real bounds
            # instead of enumerating cells.
            for bucket in self._cells.values():
                out.update(bucket)
            for entity_id, bounds in self._overflow.items():
                if bounds.intersects(query_bounds):
                    out.add(entity_id)
            return sorted(out)
        for cell in self._cells_for(query_bounds):
            out.update(self._cells.get(cell, set()))
        for entity_id, bounds in self._overflow.items():
            if bounds.intersects(query_bounds):
                out.add(entity_id)
        # Sorted, not just list(out): entity ids are strings, and Python randomizes
        # str hashing per process (no PYTHONHASHSEED pinned anywhere in this repo), so
        # set iteration order - and therefore candidate order here - is not guaranteed
        # stable across separate process invocations of the same input. Every caller
        # (RelationEngine, cad/topology.py, cad/spatial.py) either serializes this order
        # directly or builds further sets/BFS traversals from it, so pinning it here is
        # the single point that makes all of them deterministic for free.
        return sorted(out)

    def _cell_span(self, bounds: Bounds) -> float:
        span_x = (bounds.max_x - bounds.min_x) / self._cell_size + 1.0
        span_y = (bounds.max_y - bounds.min_y) / self._cell_size + 1.0
        span = span_x * span_y
        # NaN compares False against everything, including _MAX_CELLS_PER_ENTITY,
        # so a NaN/inf bound (corrupt geometry) would otherwise slip past this
        # overflow check and hit the same unbounded math.floor() range in
        # _cells_for() - treat non-finite spans as maximally degenerate instead.
        return span if math.isfinite(span) else math.inf

    def nearest(self, center: Tuple[float, float], limit: int) -> List[str]:
        _ = center
        _ = limit
        return []

    def _cells_for(self, bounds: Bounds) -> Iterable[Tuple[int, int]]:
        if not (math.isfinite(bounds.min_x) and math.isfinite(bounds.max_x)
                and math.isfinite(bounds.min_y) and math.isfinite(bounds.max_y)):
            return
        min_cx = int(math.floor(bounds.min_x / self._cell_size))
        max_cx = int(math.floor(bounds.max_x / self._cell_size))
        min_cy = int(math.floor(bounds.min_y / self._cell_size))
        max_cy = int(math.floor(bounds.max_y / self._cell_size))
        for cx in range(min_cx, max_cx + 1):
            for cy in range(min_cy, max_cy + 1):
                yield (cx, cy)


class _RTreeBackend:
    def __init__(self, rtree_index_module) -> None:
        self._rtree = rtree_index_module.Index()
        self._id_to_int: Dict[str, int] = {}
        self._int_to_id: Dict[int, str] = {}
        self._counter = 1

    def insert(self, entity_id: str, bounds: Bounds) -> None:
        iid = self._id_to_int.get(entity_id)
        if iid is None:
            iid = self._counter
            self._counter += 1
            self._id_to_int[entity_id] = iid
            self._int_to_id[iid] = entity_id
        self._rtree.insert(iid, (bounds.min_x, bounds.min_y, bounds.max_x, bounds.max_y))

    def remove(self, entity_id: str, bounds: Bounds) -> None:
        iid = self._id_to_int.get(entity_id)
        if iid is None:
            return
        self._rtree.delete(iid, (bounds.min_x, bounds.min_y, bounds.max_x, bounds.max_y))

    def intersects(self, query_bounds: Bounds) -> List[str]:
        raw = self._rtree.intersection((query_bounds.min_x, query_bounds.min_y, query_bounds.max_x, query_bounds.max_y))
        # Sorted for the same reason as _GridBackend.intersects(): callers rely on a
        # stable candidate order for byte-identical output across runs. libspatialindex's
        # own traversal order is expected to already be deterministic given deterministic
        # insertion order, but sorting a typically-small candidate list is nearly free and
        # removes any dependency on that assumption holding across library versions/builds.
        return sorted(self._int_to_id[i] for i in raw if i in self._int_to_id)

    def nearest(self, center: Tuple[float, float], limit: int) -> List[str]:
        x, y = center
        raw = self._rtree.nearest((x, y, x, y), num_results=limit)
        return [self._int_to_id[i] for i in raw if i in self._int_to_id]


def _distance_sq(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    return dx * dx + dy * dy
