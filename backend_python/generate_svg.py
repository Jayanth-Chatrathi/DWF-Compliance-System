"""Generate SVG visualization from cad_model.json or context_w2d.json.

Usage:
    python generate_svg.py ../output/cad_model.json [-o output.svg] [--doc 0]

Generates an SVG showing all primitives with their actual coordinates.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def is_point_cloud(points: List[List[float]]) -> bool:
    """Detect if a polyline is a point cloud (corrupted data scatter).
    
    Point clouds have vertices spread across an unreasonably large range,
    typically the full coordinate space (-32K to +32K). Real geometry clusters
    vertices in a much smaller local area (< 5K units).
    """
    if len(points) < 2:
        return False
    
    # Find bounding box
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    
    range_x = max_x - min_x
    range_y = max_y - min_y
    
    # Point clouds span > 5000 units in both dimensions
    # Real floor plans span < 5000 units
    return range_x > 5000 and range_y > 5000


class SVGGenerator:
    """Generate SVG from CAD model."""
    
    # Color scheme by primitive type
    PRIMITIVE_COLORS = {
        "LINE": "#333333",
        "POLYLINE": "#0077BE",
        "ARC": "#FFB703",
        "CIRCLE": "#FB5607",
        "ELLIPSE": "#FF6B6B",
        "TEXT": "#000000",
        "POINT": "#8338EC",
        "UNKNOWN": "#999999",
    }
    
    def __init__(self, margin: float = 500, scale: float = 0.1):
        self.margin = margin
        self.scale = scale
        self.elements = []
        self.min_x = float('inf')
        self.max_x = float('-inf')
        self.min_y = float('inf')
        self.max_y = float('-inf')
        self.viewport_set = False
    
    def add_polyline(
        self,
        points: List[List[float]],
        color: str,
        stroke_width: float = 2,
        label: str = "",
    ) -> None:
        """Add polyline (list of coordinate pairs).
        
        FIXED: Skip point clouds (corrupted coordinate data).
        """
        if not points or len(points) < 2:
            return
        
        # SKIP POINT CLOUDS - corrupted data
        if is_point_cloud(points):
            return
        
        # Store raw points for later scaling in to_svg()
        self.elements.append({
            "type": "polyline",
            "points": points,
            "stroke": color,
            "stroke_width": stroke_width,
            "fill": "none",
            "label": label,
        })
        
        # Update bounds
        for point in points:
            self._update_bounds(point[0], point[1])
    
    def add_circle_primitive(
        self,
        cx: float, cy: float,
        r: float,
        color: str,
        stroke_width: float = 2,
        label: str = "",
    ) -> None:
        """Add circle primitive."""
        self.elements.append({
            "type": "circle",
            "cx": cx,
            "cy": cy,
            "r": r,
            "stroke": color,
            "stroke_width": stroke_width,
            "fill": "none",
            "label": label,
        })
        self._update_bounds(cx - r, cy - r, cx + r, cy + r)
    
    def add_text(
        self,
        x: float, y: float,
        text: str,
        color: str = "#000000",
        size: int = 16,
    ) -> None:
        """Add text label."""
        self.elements.append({
            "type": "text",
            "x": x,
            "y": y,
            "text": text,
            "fill": color,
            "font_size": size,
        })
        self._update_bounds(x - 100, y - 50, x + 100, y + 50)
    
    def _update_bounds(self, *coords) -> None:
        """Update bounding box."""
        for i in range(0, len(coords), 2):
            if i + 1 < len(coords):
                x, y = coords[i], coords[i + 1]
                self.min_x = min(self.min_x, x)
                self.max_x = max(self.max_x, x)
                self.min_y = min(self.min_y, y)
                self.max_y = max(self.max_y, y)
    
    def to_svg(self) -> str:
        """Generate SVG string."""
        if math.isinf(self.min_x):
            # No elements added
            width, height = 800, 600
            viewbox = f"0 0 {width} {height}"
        else:
            # Calculate viewbox (scale coordinates)
            scaled_min_x = self.min_x * self.scale - self.margin
            scaled_min_y = self.min_y * self.scale - self.margin
            scaled_max_x = self.max_x * self.scale + self.margin
            scaled_max_y = self.max_y * self.scale + self.margin
            
            width = scaled_max_x - scaled_min_x
            height = scaled_max_y - scaled_min_y
            viewbox = f"{scaled_min_x} {scaled_min_y} {width} {height}"
        
        svg_parts = [
            f'<?xml version="1.0" encoding="UTF-8"?>',
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{viewbox}" width="1400" height="900">',
            '<defs>',
            '  <style>',
            '    path { stroke-linecap: round; stroke-linejoin: round; }',
            '    text { font-family: monospace; font-size: 14px; }',
            '    circle { stroke-linecap: round; }',
            '  </style>',
            '</defs>',
        ]
        
        # Add background
        svg_parts.append(f'<rect x="{viewbox.split()[0]}" y="{viewbox.split()[1]}" width="{width}" height="{height}" fill="#FFFFFF"/>')
        
        # Add grid
        svg_parts.extend(self._generate_grid(viewbox))
        
        # Add elements
        for elem in self.elements:
            if elem["type"] == "polyline":
                # Scale points to match viewBox
                points = elem["points"]
                path_d = f"M {points[0][0] * self.scale} {points[0][1] * self.scale}"
                for point in points[1:]:
                    path_d += f" L {point[0] * self.scale} {point[1] * self.scale}"
                path_str = f'<path d="{path_d}" stroke="{elem["stroke"]}" stroke-width="{elem["stroke_width"]}" fill="{elem["fill"]}"'
                if elem["label"]:
                    path_str += f' title="{elem["label"]}"'
                path_str += '/>'
                svg_parts.append(path_str)
            
            elif elem["type"] == "circle":
                circle_str = (
                    f'<circle cx="{elem["cx"] * self.scale}" cy="{elem["cy"] * self.scale}" '
                    f'r="{max(1, elem["r"] * self.scale)}" '
                    f'stroke="{elem["stroke"]}" stroke-width="{elem["stroke_width"]}" '
                    f'fill="{elem["fill"]}"'
                )
                if elem["label"]:
                    circle_str += f' title="{elem["label"]}"'
                circle_str += '/>'
                svg_parts.append(circle_str)
            
            elif elem["type"] == "text":
                svg_parts.append(
                    f'<text x="{elem["x"] * self.scale}" y="{elem["y"] * self.scale}" '
                    f'fill="{elem["fill"]}" font-size="{elem["font_size"]}">'
                    f'{elem["text"]}</text>'
                )
        
        # Add legend
        svg_parts.extend(self._generate_legend())
        
        svg_parts.append("</svg>")
        return "\n".join(svg_parts)
    
    def _generate_grid(self, viewbox: str) -> List[str]:
        """Generate grid lines."""
        lines = []
        try:
            parts = viewbox.split()
            vb_x = float(parts[0])
            vb_y = float(parts[1])
            vb_w = float(parts[2])
            vb_h = float(parts[3])
            
            # Adaptive grid spacing
            grid_spacing = 1000
            
            # Vertical grid lines
            x = math.ceil(vb_x / grid_spacing) * grid_spacing
            while x < vb_x + vb_w:
                lines.append(
                    f'<line x1="{x}" y1="{vb_y}" x2="{x}" y2="{vb_y + vb_h}" '
                    f'stroke="#EEEEEE" stroke-width="0.5"/>'
                )
                x += grid_spacing
            
            # Horizontal grid lines
            y = math.ceil(vb_y / grid_spacing) * grid_spacing
            while y < vb_y + vb_h:
                lines.append(
                    f'<line x1="{vb_x}" y1="{y}" x2="{vb_x + vb_w}" y2="{y}" '
                    f'stroke="#EEEEEE" stroke-width="0.5"/>'
                )
                y += grid_spacing
        except:
            pass
        
        return lines
    
    def _generate_legend(self) -> List[str]:
        """Generate legend."""
        lines = ['<g id="legend" transform="translate(20, 20)">']
        lines.append('<rect x="0" y="0" width="220" height="280" fill="white" stroke="black" stroke-width="1" opacity="0.9" rx="4"/>')
        
        lines.append('<text x="10" y="25" font-size="16" font-weight="bold">Primitives</text>')
        
        y = 45
        for prim_type, color in sorted(self.PRIMITIVE_COLORS.items()):
            lines.append(f'<line x1="10" y1="{y}" x2="40" y2="{y}" stroke="{color}" stroke-width="2"/>')
            lines.append(f'<text x="50" y="{y + 4}" font-size="12">{prim_type}</text>')
            y += 25
        
        lines.append("</g>")
        return lines


def visualize_document_from_cad(doc: Dict[str, Any], svg_gen: SVGGenerator, doc_num: int) -> None:
    """Visualize a single CAD document."""
    
    # Process unknown_entities with geometry
    unknown = doc.get('unknown_entities', [])
    
    for entity in unknown:
        entity_id = entity.get('entity_id', '?')
        prim_type = entity.get('primitive_type', 'UNKNOWN')
        color = SVGGenerator.PRIMITIVE_COLORS.get(prim_type, SVGGenerator.PRIMITIVE_COLORS['UNKNOWN'])
        
        geom = entity.get('geometry')
        if not geom:
            continue
        
        # Handle polyline/polygon (list of points)
        if 'points' in geom:
            points = geom.get('points', [])
            if points and len(points) >= 2:
                svg_gen.add_polyline(
                    points,
                    color=color,
                    stroke_width=2,
                    label=f"{prim_type}: {entity_id}",
                )


def main() -> int:
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Generate SVG from cad_model.json with actual geometry"
    )
    parser.add_argument("input", help="Path to cad_model.json or context_w2d.json")
    parser.add_argument("-o", "--output", default="visualization.svg",
                        help="Output SVG file (default: visualization.svg)")
    parser.add_argument("--doc", type=int, default=0,
                        help="Document index to visualize (default: 0)")
    parser.add_argument("--scale", type=float, default=0.1,
                        help="Scale factor (default: 0.1)")
    args = parser.parse_args()
    
    input_path = Path(args.input)
    if not input_path.exists():
        print(f"Error: {input_path} not found", file=sys.stderr)
        return 1
    
    print(f"Loading {input_path.name}...")
    with open(input_path) as f:
        data = json.load(f)
    
    documents = data.get("documents", [])
    if args.doc >= len(documents):
        print(f"Error: Document index {args.doc} out of range (0-{len(documents) - 1})",
              file=sys.stderr)
        return 1
    
    doc = documents[args.doc]
    
    # Determine source file name
    if 'source_file' in doc:
        source_file = doc.get('source_file', 'unknown')
    elif 'file' in doc:
        source_file = doc.get('file', 'unknown')
    else:
        source_file = f'Document {args.doc}'
    
    print(f"Visualizing document {args.doc}: {source_file}")
    
    entity_count = doc.get('entity_count', 0)
    if entity_count == 0:
        # Count entities manually
        entity_count = len(doc.get('unknown_entities', []))
    print(f"  Entities: {entity_count}")
    
    svg_gen = SVGGenerator(margin=5000, scale=args.scale)
    visualize_document_from_cad(doc, svg_gen, args.doc)
    
    svg_output = svg_gen.to_svg()
    
    output_path = Path(args.output)
    output_path.write_text(svg_output, encoding="utf-8")
    print("SVG saved to " + str(output_path))
    
    # Print bounds
    if not math.isinf(svg_gen.min_x):
        print(f"  Bounds: X=[{svg_gen.min_x:.0f}, {svg_gen.max_x:.0f}] Y=[{svg_gen.min_y:.0f}, {svg_gen.max_y:.0f}]")
        print(f"  Elements drawn: {len(svg_gen.elements)}")
    
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

