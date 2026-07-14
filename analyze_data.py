import json
import math
from pathlib import Path

# Find cad_model.json
base = Path(__file__).parent
output_file = base / 'output' / 'cad_model.json'

with open(output_file) as f:
    data = json.load(f)

doc = data['documents'][0]
unknown = doc.get('unknown_entities', [])

print("Document 0 Analysis:")
print("=" * 60)
print(f"Total unknown_entities: {len(unknown)}")

type_counts = {}
has_points = 0
for e in unknown:
    ptype = e.get('primitive_type', 'UNKNOWN')
    type_counts[ptype] = type_counts.get(ptype, 0) + 1
    geom = e.get('geometry', {})
    if 'points' in geom and geom['points']:
        has_points += 1

print("\nPrimitive types:")
for ptype in sorted(type_counts.keys()):
    print(f"  {ptype}: {type_counts[ptype]}")

print(f"\nEntities with geometry.points: {has_points} / {len(unknown)}")

# Sample some polylines to see if they look structural
print("\n" + "=" * 60)
print("Sampling 12 entities with geometry.points:")
print("=" * 60)

count = 0
for e in unknown:
    if count >= 12:
        break
    geom = e.get('geometry', {})
    if 'points' in geom and geom['points'] and len(geom['points']) >= 2:
        points = geom['points']
        print(f"\n[{count}] Entity {e.get('entity_id', '?')[:16]} ({e.get('primitive_type')})")
        print(f"    Vertices: {len(points)}")
        print(f"    First 3 points: {points[:3]}")
        print(f"    Last 3 points: {points[-3:]}")
        
        # Calculate spread
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        span_x = max(xs) - min(xs)
        span_y = max(ys) - min(ys)
        print(f"    X range: [{min(xs)}, {max(xs)}] span={span_x}")
        print(f"    Y range: [{min(ys)}, {max(ys)}] span={span_y}")
        
        # Check if closed
        if points[0] == points[-1]:
            print(f"    CLOSED shape")
        else:
            print(f"    OPEN line")
        
        count += 1
