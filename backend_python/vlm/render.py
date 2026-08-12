"""Render normalized CAD page geometry to PNG image tiles.

Uses ezdxf's matplotlib backend when available, with a Pillow-only fallback
that draws wall segments as lines on a white canvas.  Aspose.CAD image export
is used when the environment requests it (set VLM_RENDERER=aspose).

Output layout (inside *render_dir*):
    page_{page_id}_full.png       — whole drawing at target resolution
    page_{page_id}_tile_{r}_{c}.png — tiled sub-images with overlap

Each tile's metadata is returned so callers can convert pixel coordinates
back to CAD millimetre coordinates.
"""
from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

LOGGER = logging.getLogger(__name__)

# Target dimensions for the rendered full image (px).
# Larger = more legible room labels; smaller = less RAM and faster VLM inference.
_DEFAULT_FULL_PX = 4096
# Each tile's pixel size and fractional overlap between adjacent tiles.
_DEFAULT_TILE_PX = 1536
_DEFAULT_OVERLAP = 0.15


@dataclass
class TileInfo:
    """Pixel and CAD-coordinate metadata for a single rendered tile."""

    path: Path
    page_id: str
    row: int
    col: int
    # Pixel rectangle within the full image (inclusive)
    px_x0: int
    px_y0: int
    px_x1: int
    px_y1: int
    # Corresponding CAD bounding box in millimetres
    cad_x0: float
    cad_y0: float
    cad_x1: float
    cad_y1: float
    # Scale factor: how many mm per pixel in this tile
    mm_per_px: float

    def pixel_to_cad(self, px: float, py: float) -> Tuple[float, float]:
        """Convert tile-relative pixel coordinates to CAD millimetre coordinates."""
        cad_x = self.cad_x0 + px * self.mm_per_px
        # Note: pixel y grows downward, CAD y grows upward — flip here.
        tile_h_px = self.px_y1 - self.px_y0
        cad_y = self.cad_y1 - py * self.mm_per_px
        return cad_x, cad_y


@dataclass
class PageRenderResult:
    """All render artefacts for one drawing page."""

    page_id: str
    full_image_path: Optional[Path]
    tiles: List[TileInfo]
    cad_bbox: Tuple[float, float, float, float]  # (x0, y0, x1, y1) in mm


def render_page_tiles(
    page_semantic_path: Path,
    entity_registry_path: Optional[Path],
    render_dir: Path,
    tile_size_px: int = _DEFAULT_TILE_PX,
    overlap: float = _DEFAULT_OVERLAP,
    full_px: int = _DEFAULT_FULL_PX,
) -> List[PageRenderResult]:
    """Render every page in *page_semantic_path* to PNG tiles.

    Parameters
    ----------
    page_semantic_path:
        Path to the ``page_semantic.json`` produced by the pipeline.
    entity_registry_path:
        Path to the entity registry JSON (may be None; inferred from
        page_semantic if omitted).
    render_dir:
        Directory where PNG files are written.
    tile_size_px:
        Pixel size (width and height) of each tile.
    overlap:
        Fractional overlap between adjacent tiles (0–0.5).
    full_px:
        Long-edge pixel size of the full-page render before tiling.

    Returns
    -------
    List[PageRenderResult]
        One entry per page, each carrying tile metadata.
    """
    render_dir.mkdir(parents=True, exist_ok=True)

    payload = json.loads(page_semantic_path.read_text(encoding="utf-8"))

    # Resolve entity registry
    reg_path: Optional[Path] = entity_registry_path
    if reg_path is None:
        raw = str(payload.get("entity_registry") or "")
        if raw:
            reg_path = Path(raw)
            if not reg_path.is_absolute():
                reg_path = page_semantic_path.parent / reg_path

    entities_by_page = _load_entities_by_page(payload, reg_path, page_semantic_path)

    results: List[PageRenderResult] = []
    for page in payload.get("pages", []):
        page_id = str(page.get("page_id") or "")
        if not page_id:
            continue
        entities = entities_by_page.get(page_id, [])
        result = _render_one_page(
            page_id=page_id,
            entities=entities,
            page_bbox=page.get("bounding_box"),
            render_dir=render_dir,
            tile_size_px=tile_size_px,
            overlap=overlap,
            full_px=full_px,
        )
        results.append(result)

    return results


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _load_entities_by_page(
    payload: Dict[str, Any],
    reg_path: Optional[Path],
    page_semantic_path: Path,
) -> Dict[str, List[Dict[str, Any]]]:
    """Return a mapping of page_id → list of entity dicts."""
    by_page: Dict[str, List[Dict[str, Any]]] = {}

    if reg_path is not None and reg_path.exists():
        try:
            registry_payload = json.loads(reg_path.read_text(encoding="utf-8"))
            entities_by_id: Dict[str, Dict[str, Any]] = {
                str(e.get("entity_id")): e
                for e in registry_payload.get("entities", [])
                if isinstance(e, dict) and e.get("entity_id")
            }
            for page in payload.get("pages", []):
                page_id = str(page.get("page_id") or "")
                page_entities: List[Dict[str, Any]] = []
                for eid in page.get("entity_ids", []):
                    entity = entities_by_id.get(str(eid))
                    if entity:
                        flat = dict(entity)
                        flat["page_id"] = page_id
                        page_entities.append(flat)
                by_page[page_id] = page_entities
            return by_page
        except Exception as exc:
            LOGGER.warning("Failed to load entity registry for rendering: %s", exc)

    # Fallback: entities embedded directly in pages
    for page in payload.get("pages", []):
        page_id = str(page.get("page_id") or "")
        by_page[page_id] = list(page.get("entities", []))

    return by_page


def _render_one_page(
    page_id: str,
    entities: List[Dict[str, Any]],
    page_bbox: Any,
    render_dir: Path,
    tile_size_px: int,
    overlap: float,
    full_px: int,
) -> PageRenderResult:
    """Render a single page and slice it into tiles."""
    cad_bbox = _compute_bbox(entities, page_bbox)
    cad_x0, cad_y0, cad_x1, cad_y1 = cad_bbox
    cad_w = cad_x1 - cad_x0 or 1.0
    cad_h = cad_y1 - cad_y0 or 1.0

    # Compute full image pixel dimensions preserving aspect ratio
    if cad_w >= cad_h:
        img_w = full_px
        img_h = max(1, round(full_px * cad_h / cad_w))
    else:
        img_h = full_px
        img_w = max(1, round(full_px * cad_w / cad_h))

    mm_per_px = cad_w / img_w  # same for both axes

    full_path = render_dir / f"page_{page_id}_full.png"
    _draw_full_image(entities, cad_bbox, img_w, img_h, full_path)

    tiles = list(
        _slice_tiles(
            full_path=full_path,
            page_id=page_id,
            render_dir=render_dir,
            img_w=img_w,
            img_h=img_h,
            tile_size_px=tile_size_px,
            overlap=overlap,
            cad_x0=cad_x0,
            cad_y0=cad_y0,
            mm_per_px=mm_per_px,
            cad_h=cad_h,
        )
    )

    return PageRenderResult(
        page_id=page_id,
        full_image_path=full_path,
        tiles=tiles,
        cad_bbox=cad_bbox,
    )


def _compute_bbox(
    entities: List[Dict[str, Any]],
    page_bbox: Any,
) -> Tuple[float, float, float, float]:
    """Derive the drawing bounding box from page metadata or entity geometry."""
    if isinstance(page_bbox, dict):
        try:
            x0 = float(page_bbox.get("min_x") or page_bbox.get("x_min") or 0)
            y0 = float(page_bbox.get("min_y") or page_bbox.get("y_min") or 0)
            x1 = float(page_bbox.get("max_x") or page_bbox.get("x_max") or 0)
            y1 = float(page_bbox.get("max_y") or page_bbox.get("y_max") or 0)
            if x1 > x0 and y1 > y0:
                return x0, y0, x1, y1
        except (TypeError, ValueError):
            pass

    xs: List[float] = []
    ys: List[float] = []
    for entity in entities:
        geom = entity.get("geometry") or {}
        for key in ("start", "end", "insert", "center", "centroid", "position"):
            pt = geom.get(key)
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                xs.append(float(pt[0]))
                ys.append(float(pt[1]))
        for pt in (geom.get("vertices") or geom.get("points") or []):
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                xs.append(float(pt[0]))
                ys.append(float(pt[1]))

    if len(xs) < 2:
        return 0.0, 0.0, 1000.0, 1000.0

    pad = max(500.0, (max(xs) - min(xs)) * 0.02)
    return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


def _draw_full_image(
    entities: List[Dict[str, Any]],
    cad_bbox: Tuple[float, float, float, float],
    img_w: int,
    img_h: int,
    output_path: Path,
) -> None:
    """Draw wall outlines and text labels onto a PNG."""
    cad_x0, cad_y0, cad_x1, cad_y1 = cad_bbox
    cad_w = cad_x1 - cad_x0 or 1.0
    cad_h = cad_y1 - cad_y0 or 1.0

    def to_px(x: float, y: float) -> Tuple[int, int]:
        px = round((x - cad_x0) / cad_w * img_w)
        py = round((1.0 - (y - cad_y0) / cad_h) * img_h)  # flip y
        return px, py

    # Try ezdxf + matplotlib first; fall back to Pillow-only
    renderer = os.environ.get("VLM_RENDERER", "auto").lower()
    if renderer != "pillow":
        try:
            _draw_with_matplotlib(entities, to_px, img_w, img_h, output_path)
            return
        except ImportError:
            LOGGER.debug("matplotlib/ezdxf not available, falling back to Pillow renderer")
        except Exception as exc:
            LOGGER.warning("matplotlib renderer failed (%s), falling back to Pillow", exc)

    _draw_with_pillow(entities, to_px, img_w, img_h, output_path)


def _draw_with_pillow(
    entities: List[Dict[str, Any]],
    to_px: Any,
    img_w: int,
    img_h: int,
    output_path: Path,
) -> None:
    """Pillow-only renderer: draws lines and text on a white background."""
    from PIL import Image, ImageDraw, ImageFont  # type: ignore

    img = Image.new("RGB", (img_w, img_h), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)

    try:
        font_large = ImageFont.truetype("arial.ttf", max(10, img_w // 150))
        font_small = ImageFont.truetype("arial.ttf", max(8, img_w // 200))
    except (IOError, OSError):
        font_large = ImageFont.load_default()
        font_small = font_large

    for entity in entities:
        geom = entity.get("geometry") or {}
        primitive = str(entity.get("primitive_type") or entity.get("entity_type") or entity.get("type") or "").upper()
        source = entity.get("source") or {}
        layer = str(source.get("original_layer") or entity.get("layer") or "").lower()
        text_content = entity.get("text_content") or entity.get("text") or ""

        # Walls — dark grey lines
        if primitive in ("LINE", "POLYLINE", "LWPOLYLINE") or "wall" in layer:
            start = geom.get("start")
            end = geom.get("end")
            if isinstance(start, (list, tuple)) and isinstance(end, (list, tuple)) and len(start) >= 2 and len(end) >= 2:
                x0, y0 = to_px(float(start[0]), float(start[1]))
                x1, y1 = to_px(float(end[0]), float(end[1]))
                draw.line([(x0, y0), (x1, y1)], fill=(60, 60, 60), width=max(1, img_w // 800))
            # Polyline vertices
            for pts_key in ("vertices", "points"):
                pts = geom.get(pts_key) or []
                if len(pts) >= 2:
                    pixel_pts = [to_px(float(p[0]), float(p[1])) for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2]
                    if len(pixel_pts) >= 2:
                        draw.line(pixel_pts, fill=(60, 60, 60), width=max(1, img_w // 800))

        # Dimension lines — blue
        if primitive == "DIMENSION":
            pts: List[Any] = []
            for key in ("text_midpoint", "defpoint"):
                pt = geom.get(key)
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    pts.append(to_px(float(pt[0]), float(pt[1])))
            for ref in (geom.get("reference_points") or []):
                if isinstance(ref, (list, tuple)) and len(ref) >= 2:
                    pts.append(to_px(float(ref[0]), float(ref[1])))
            if len(pts) >= 2:
                draw.line(pts, fill=(0, 100, 200), width=1)
            if text_content:
                px, py = pts[0] if pts else (0, 0)
                draw.text((px, py - 12), str(text_content), fill=(0, 100, 200), font=font_small)

        # Room labels and area text
        if primitive in ("TEXT", "MTEXT") or text_content:
            if text_content:
                ins = geom.get("insert") or geom.get("position") or geom.get("centroid")
                if isinstance(ins, (list, tuple)) and len(ins) >= 2:
                    px, py = to_px(float(ins[0]), float(ins[1]))
                    color = (180, 0, 0) if any(kw in str(text_content).upper() for kw in ("SHOP", "ROOM", "TOILET", "CORRIDOR", "LOBBY", "AREA", "SQ.M", "SQM")) else (100, 60, 0)
                    draw.text((px, py), str(text_content), fill=color, font=font_large)

    img.save(str(output_path), format="PNG", optimize=False)
    LOGGER.debug("Rendered full page image: %s (%dx%d px)", output_path, img_w, img_h)


def _draw_with_matplotlib(
    entities: List[Dict[str, Any]],
    to_px: Any,
    img_w: int,
    img_h: int,
    output_path: Path,
) -> None:
    """Matplotlib renderer — produces cleaner output but requires matplotlib."""
    import matplotlib  # type: ignore
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore
    import matplotlib.patches as mpatches  # type: ignore

    dpi = 100
    fig, ax = plt.subplots(figsize=(img_w / dpi, img_h / dpi), dpi=dpi)
    ax.set_xlim(0, img_w)
    ax.set_ylim(0, img_h)
    ax.set_aspect("equal")
    ax.axis("off")
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    for entity in entities:
        geom = entity.get("geometry") or {}
        primitive = str(entity.get("primitive_type") or entity.get("entity_type") or entity.get("type") or "").upper()
        source = entity.get("source") or {}
        layer = str(source.get("original_layer") or entity.get("layer") or "").lower()
        text_content = entity.get("text_content") or entity.get("text") or ""

        is_wall = primitive in ("LINE", "POLYLINE", "LWPOLYLINE") or "wall" in layer

        if is_wall:
            start = geom.get("start")
            end = geom.get("end")
            if isinstance(start, (list, tuple)) and isinstance(end, (list, tuple)) and len(start) >= 2 and len(end) >= 2:
                x0, y0 = to_px(float(start[0]), float(start[1]))
                x1, y1 = to_px(float(end[0]), float(end[1]))
                ax.plot([x0, x1], [img_h - y0, img_h - y1], color="black", linewidth=0.8)

        if primitive == "DIMENSION" and text_content:
            ins = geom.get("text_midpoint") or geom.get("defpoint")
            if isinstance(ins, (list, tuple)) and len(ins) >= 2:
                px, py = to_px(float(ins[0]), float(ins[1]))
                ax.text(px, img_h - py, str(text_content), fontsize=5, color="navy", ha="center")

        if text_content and primitive in ("TEXT", "MTEXT"):
            ins = geom.get("insert") or geom.get("position") or geom.get("centroid")
            if isinstance(ins, (list, tuple)) and len(ins) >= 2:
                px, py = to_px(float(ins[0]), float(ins[1]))
                color = "darkred" if any(kw in str(text_content).upper() for kw in ("SHOP", "ROOM", "AREA", "SQ.M")) else "saddlebrown"
                fontsize = max(5, img_w // 250)
                ax.text(px, img_h - py, str(text_content), fontsize=fontsize, color=color, ha="left", va="bottom")

    fig.savefig(str(output_path), dpi=dpi, bbox_inches="tight", pad_inches=0)
    plt.close(fig)
    LOGGER.debug("Rendered (matplotlib) full page image: %s", output_path)


def _slice_tiles(
    full_path: Path,
    page_id: str,
    render_dir: Path,
    img_w: int,
    img_h: int,
    tile_size_px: int,
    overlap: float,
    cad_x0: float,
    cad_y0: float,
    mm_per_px: float,
    cad_h: float,
) -> Iterator[TileInfo]:
    """Cut the full image into overlapping tiles and yield TileInfo for each."""
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        LOGGER.warning("Pillow not available — cannot slice tiles; returning full image as single tile")
        yield TileInfo(
            path=full_path,
            page_id=page_id,
            row=0,
            col=0,
            px_x0=0,
            px_y0=0,
            px_x1=img_w,
            px_y1=img_h,
            cad_x0=cad_x0,
            cad_y0=cad_y0,
            cad_x1=cad_x0 + img_w * mm_per_px,
            cad_y1=cad_y0 + img_h * mm_per_px,
            mm_per_px=mm_per_px,
        )
        return

    stride = max(1, round(tile_size_px * (1.0 - overlap)))
    cols = max(1, math.ceil((img_w - tile_size_px) / stride) + 1) if img_w > tile_size_px else 1
    rows = max(1, math.ceil((img_h - tile_size_px) / stride) + 1) if img_h > tile_size_px else 1

    with Image.open(str(full_path)) as full_img:
        for row in range(rows):
            for col in range(cols):
                px_x0 = min(col * stride, max(0, img_w - tile_size_px))
                px_y0 = min(row * stride, max(0, img_h - tile_size_px))
                px_x1 = min(px_x0 + tile_size_px, img_w)
                px_y1 = min(px_y0 + tile_size_px, img_h)

                tile_path = render_dir / f"page_{page_id}_tile_{row}_{col}.png"
                tile_img = full_img.crop((px_x0, px_y0, px_x1, px_y1))
                tile_img.save(str(tile_path), format="PNG")

                # CAD coords: pixel (0,0) in tile = top-left of crop in full image
                # CAD y is flipped (pixel y grows down, CAD y grows up)
                t_cad_x0 = cad_x0 + px_x0 * mm_per_px
                t_cad_y1 = cad_y0 + (img_h - px_y0) * mm_per_px  # top of tile in CAD
                t_cad_x1 = cad_x0 + px_x1 * mm_per_px
                t_cad_y0 = cad_y0 + (img_h - px_y1) * mm_per_px  # bottom of tile in CAD

                yield TileInfo(
                    path=tile_path,
                    page_id=page_id,
                    row=row,
                    col=col,
                    px_x0=px_x0,
                    px_y0=px_y0,
                    px_x1=px_x1,
                    px_y1=px_y1,
                    cad_x0=t_cad_x0,
                    cad_y0=t_cad_y0,
                    cad_x1=t_cad_x1,
                    cad_y1=t_cad_y1,
                    mm_per_px=mm_per_px,
                )
