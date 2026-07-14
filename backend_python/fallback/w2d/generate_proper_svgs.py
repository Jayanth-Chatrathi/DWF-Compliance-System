"""
Parse all W2D files and extract geometry for SVG generation.
Uses proper binary parsing instead of heuristic decoder.
"""

import json
import glob
from pathlib import Path
from proper_w2d_parser import parse_w2d_file, DrawCommand
from typing import List, Dict, Any

def collect_w2d_geometry(w2d_dir: str) -> Dict[str, List[Dict[str, Any]]]:
    """Collect geometry from all W2D files in extracted directory"""
    
    w2d_files = glob.glob(f"{w2d_dir}/**/*.w2d", recursive=True)
    print(f"Found {len(w2d_files)} W2D files")
    
    all_geometry = {}
    
    for w2d_path in sorted(w2d_files)[:5]:  # Process first 5 for testing
        filename = Path(w2d_path).name
        print(f"\nProcessing: {filename}")
        
        try:
            commands, data_size = parse_w2d_file(w2d_path)
            
            # Filter to actual geometry commands
            geometry_commands = [c for c in commands if c.type_name in ["LINE", "POLYLINE", "CIRCLE", "COLOR"]]
            
            print(f"  Total commands: {len(commands)}")
            print(f"  Geometry commands: {len(geometry_commands)}")
            
            # Organize by type
            by_type = {}
            for cmd in geometry_commands:
                if cmd.type_name not in by_type:
                    by_type[cmd.type_name] = []
                by_type[cmd.type_name].append(cmd)
            
            print(f"  Types found: {list(by_type.keys())}")
            for t, cmds in by_type.items():
                print(f"    {t}: {len(cmds)}")
            
            # Convert to JSON-serializable format
            geometry_list = []
            for cmd in geometry_commands:
                record = {
                    "type": cmd.type_name,
                    "opcode": hex(cmd.opcode),
                }
                
                if cmd.type_name in ["LINE", "POLYLINE"]:
                    record["points"] = [[p.x, p.y] for p in cmd.points]
                elif cmd.type_name == "CIRCLE":
                    record["center"] = [cmd.points[0].x, cmd.points[0].y]
                    record["radius"] = cmd.radius
                elif cmd.type_name == "COLOR":
                    record["color"] = hex(cmd.color)
                
                geometry_list.append(record)
            
            all_geometry[filename] = {
                "file": w2d_path,
                "geometry_count": len(geometry_list),
                "geometry": geometry_list
            }
            
        except Exception as e:
            print(f"  ERROR: {e}")
    
    return all_geometry

def generate_svg_from_geometry(filename: str, geometry: List[Dict[str, Any]], output_path: str, log_file: str = None):
    """Generate SVG from parsed geometry"""
    
    def log(msg):
        if log_file:
            with open(log_file, 'a') as f:
                f.write(msg + "\n")
        print(msg)
    
    if not geometry:
        log(f"  No geometry for {filename}")
        return
    
    # Collect all points to find bounds - filter outliers
    all_x = []
    all_y = []
    outlier_count = 0
    
    for geo in geometry:
        if "points" in geo:
            for point in geo["points"]:
                # Filter out massive outliers (> 10M units)
                if abs(point[0]) < 10000000 and abs(point[1]) < 10000000:
                    all_x.append(point[0])
                    all_y.append(point[1])
                else:
                    outlier_count += 1
        elif "center" in geo:
            if abs(geo["center"][0]) < 10000000 and abs(geo["center"][1]) < 10000000:
                all_x.append(geo["center"][0])
                all_y.append(geo["center"][1])
            else:
                outlier_count += 1
    
    if outlier_count > 0:
        log(f"  Filtered {outlier_count} outlier coordinates")
    
    if not all_x:
        log(f"  No points in {filename}")
        return
    
    min_x, max_x = min(all_x), max(all_x)
    min_y, max_y = min(all_y), max(all_y)
    width = max_x - min_x + 100
    height = max_y - min_y + 100
    
    log(f"  Bounds: X[{min_x:.0f}, {max_x:.0f}] Y[{min_y:.0f}, {max_y:.0f}]")
    log(f"  Size: {width:.0f} x {height:.0f}")
    
    # Build SVG
    svg_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{min_x-50} {min_y-50} {width} {height}" width="1400" height="900">',
        '<defs><style>',
        'path { stroke-linecap: round; stroke-linejoin: round; }',
        'circle { fill: none; stroke-linecap: round; }',
        '</style></defs>',
        f'<rect x="{min_x-50}" y="{min_y-50}" width="{width}" height="{height}" fill="#FFFFFF"/>',
    ]
    
    # Add grid
    grid_size = 500
    for x in range(int(min_x - 50), int(max_x + 50), grid_size):
        svg_lines.append(f'<line x1="{x}" y1="{min_y-50}" x2="{x}" y2="{max_y+50}" stroke="#EEEEEE" stroke-width="0.5"/>')
    for y in range(int(min_y - 50), int(max_y + 50), grid_size):
        svg_lines.append(f'<line x1="{min_x-50}" y1="{y}" x2="{max_x+50}" y2="{y}" stroke="#EEEEEE" stroke-width="0.5"/>')
    
    # Add geometry
    line_count = 0
    polyline_count = 0
    circle_count = 0
    
    for geo in geometry:
        if geo["type"] == "LINE":
            points = geo["points"]
            if len(points) >= 2:
                svg_lines.append(f'<line x1="{points[0][0]}" y1="{points[0][1]}" x2="{points[1][0]}" y2="{points[1][1]}" stroke="#333333" stroke-width="1"/>')
                line_count += 1
        
        elif geo["type"] == "POLYLINE":
            points = geo["points"]
            if len(points) >= 2:
                path_data = f"M {points[0][0]} {points[0][1]}"
                for p in points[1:]:
                    path_data += f" L {p[0]} {p[1]}"
                svg_lines.append(f'<path d="{path_data}" stroke="#0077BE" stroke-width="2" fill="none"/>')
                polyline_count += 1
        
        elif geo["type"] == "CIRCLE":
            center = geo["center"]
            radius = geo["radius"]
            svg_lines.append(f'<circle cx="{center[0]}" cy="{center[1]}" r="{radius}" stroke="#FB5607" stroke-width="2"/>')
            circle_count += 1
    
    svg_lines.append('</svg>')
    
    # Write SVG
    with open(output_path, 'w') as f:
        f.write('\n'.join(svg_lines))
    
    log(f"  Generated SVG: {line_count} lines, {polyline_count} polylines, {circle_count} circles")
    log(f"  File size: {len(''.join(svg_lines))/1024:.1f} KB")

if __name__ == "__main__":
    import os
    
    # Use absolute paths
    base_dir = r"c:\Users\navya\DWF-Compliance-System"
    w2d_dir = os.path.join(base_dir, "output", "extracted")
    output_dir = os.path.join(base_dir, "output")
    log_file = os.path.join(output_dir, "proper_svg_generation.log")
    
    with open(log_file, 'w') as f:
        f.write("=" * 60 + "\n")
        f.write(f"Parsing W2D files from: {w2d_dir}\n")
        f.write("=" * 60 + "\n")
    
    geometry_data = collect_w2d_geometry(w2d_dir)
    
    with open(log_file, 'a') as f:
        f.write("\n" + "=" * 60 + "\n")
        f.write("Generating SVGs from parsed geometry\n")
        f.write("=" * 60 + "\n")
    
    for filename, data in geometry_data.items():
        output_path = os.path.join(output_dir, f"proper_svg_{filename.replace('.w2d', '.svg')}")
        with open(log_file, 'a') as f:
            f.write(f"\n{filename}:\n")
        print(f"Processing {filename}...")
        generate_svg_from_geometry(filename, data["geometry"], output_path, log_file)
