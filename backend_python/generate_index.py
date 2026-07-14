"""Generate interactive HTML index for SVG visualizations."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List


def generate_index(data_path: str = "../output/cad_model_enriched.json", 
                   output_dir: str = "../output") -> None:
    """Generate HTML index for all visualizations."""
    
    # Load data
    with open(data_path) as f:
        data = json.load(f)
    
    documents = data.get("documents", [])
    
    # Create HTML
    html_parts = [
        '<!DOCTYPE html>',
        '<html lang="en">',
        '<head>',
        '  <meta charset="UTF-8">',
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0">',
        '  <title>CAD Model Visualization</title>',
        '  <style>',
        '    * { margin: 0; padding: 0; box-sizing: border-box; }',
        '    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #f5f5f5; padding: 20px; }',
        '    .container { max-width: 1400px; margin: 0 auto; }',
        '    h1 { color: #333; margin-bottom: 10px; }',
        '    .summary { background: white; padding: 20px; border-radius: 8px; margin-bottom: 30px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }',
        '    .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 15px; margin-top: 15px; }',
        '    .stat { background: #f8f8f8; padding: 15px; border-radius: 4px; border-left: 4px solid #0077be; }',
        '    .stat-value { font-size: 24px; font-weight: bold; color: #0077be; }',
        '    .stat-label { font-size: 12px; color: #666; margin-top: 5px; }',
        '    .documents { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 20px; }',
        '    .doc-card { background: white; border-radius: 8px; overflow: hidden; box-shadow: 0 2px 8px rgba(0,0,0,0.1); transition: transform 0.2s, box-shadow 0.2s; }',
        '    .doc-card:hover { transform: translateY(-4px); box-shadow: 0 4px 12px rgba(0,0,0,0.15); }',
        '    .doc-header { background: linear-gradient(135deg, #0077be, #005a9c); color: white; padding: 20px; }',
        '    .doc-title { font-size: 16px; font-weight: bold; margin-bottom: 5px; }',
        '    .doc-file { font-size: 12px; opacity: 0.9; }',
        '    .doc-body { padding: 20px; }',
        '    .doc-stats { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; font-size: 13px; margin-bottom: 15px; }',
        '    .stat-item { display: flex; justify-content: space-between; padding: 5px 0; border-bottom: 1px solid #eee; }',
        '    .stat-value { color: #0077be; font-weight: bold; }',
        '    .btn-viz { display: block; text-align: center; background: #0077be; color: white; padding: 10px; border-radius: 4px; text-decoration: none; font-size: 14px; font-weight: bold; transition: background 0.2s; }',
        '    .btn-viz:hover { background: #005a9c; }',
        '    .legend { background: white; padding: 20px; border-radius: 8px; margin-top: 30px; }',
        '    .legend-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 15px; margin-top: 15px; }',
        '    .legend-item { display: flex; align-items: center; gap: 10px; }',
        '    .legend-color { width: 30px; height: 3px; }',
        '  </style>',
        '</head>',
        '<body>',
        '  <div class="container">',
        '    <h1>🏗️ CAD Model Visualization</h1>',
        '    <p>Interactive SVG visualizations of extracted DWF/W2D geometries</p>',
        '',
        '    <div class="summary">',
        '      <h2>Summary</h2>',
        f'      <p>Total documents: <strong>{len(documents)}</strong></p>',
        f'      <p>Total entities: <strong>{sum(d.get("entity_count", 0) for d in documents)}</strong></p>',
        '      <div class="stats">',
    ]
    
    # Calculate totals
    entity_totals = {}
    for doc in documents:
        for key, value in doc.get("type_counts", {}).items():
            entity_totals[key] = entity_totals.get(key, 0) + value
    
    for entity_type, count in sorted(entity_totals.items(), key=lambda x: -x[1])[:8]:
        html_parts.append(f'        <div class="stat"><div class="stat-value">{count}</div><div class="stat-label">{entity_type}s</div></div>')
    
    html_parts.extend([
        '      </div>',
        '    </div>',
        '',
        '    <h2>Documents</h2>',
        '    <div class="documents">',
    ])
    
    # Add document cards
    for i, doc in enumerate(documents):
        source_file = doc.get("source_file", f"Document {i}")
        entity_count = doc.get("entity_count", 0)
        type_counts = doc.get("type_counts", {})
        
        html_parts.extend([
            '      <div class="doc-card">',
            '        <div class="doc-header">',
            f'          <div class="doc-title">Document {i + 1}</div>',
            f'          <div class="doc-file">{source_file}</div>',
            '        </div>',
            '        <div class="doc-body">',
            '          <div class="doc-stats">',
            f'            <div class="stat-item"><span>Total Entities</span><span class="stat-value">{entity_count}</span></div>',
            f'            <div class="stat-item"><span>Entity Types</span><span class="stat-value">{len(type_counts)}</span></div>',
        ])
        
        # Top 3 entity types
        top_types = sorted(type_counts.items(), key=lambda x: -x[1])[:3]
        for entity_type, count in top_types:
            html_parts.append(f'            <div class="stat-item"><span>{entity_type}</span><span class="stat-value">{count}</span></div>')
        
        html_parts.extend([
            '          </div>',
            f'          <a href="visualization_doc{i}.svg" class="btn-viz">View Visualization →</a>',
            '        </div>',
            '      </div>',
        ])
    
    # Add legend
    colors = {
        "wall": "#333333",
        "door": "#FF6B6B",
        "window": "#4ECDC4",
        "room": "#F7F7F7",
        "room_label": "#000000",
        "text_label": "#0077BE",
        "arc": "#FFB703",
        "circle": "#FB5607",
        "block": "#8338EC",
        "hatch": "#CCCCCC",
        "leader": "#FFBE0B",
        "unknown": "#999999",
    }
    
    html_parts.extend([
        '    </div>',
        '',
        '    <div class="legend">',
        '      <h2>Color Legend</h2>',
        '      <div class="legend-grid">',
    ])
    
    for entity_type, color in colors.items():
        html_parts.append(f'        <div class="legend-item"><div class="legend-color" style="background: {color};"></div><span>{entity_type.capitalize()}</span></div>')
    
    html_parts.extend([
        '      </div>',
        '    </div>',
        '',
        '    <footer style="margin-top: 40px; padding-top: 20px; border-top: 1px solid #ddd; color: #666; font-size: 12px; text-align: center;">',
        '      <p>Generated by DWF Compliance System Phase 15</p>',
        '    </footer>',
        '  </div>',
        '</body>',
        '</html>',
    ])
    
    # Write index
    output_path = Path(output_dir) / "index.html"
    output_path.write_text("\n".join(html_parts), encoding="utf-8")
    print(f"✓ HTML index saved to {output_path}")


if __name__ == "__main__":
    generate_index()
