#!/usr/bin/env python
import json

m = json.load(open('../output/cad_model_enriched.json'))
d = m['documents'][0]
unknown = d.get('unknown_entities', [])
enriched = [e for e in unknown if 'w2d_context' in e]
print(f"Total unknown entities: {len(unknown)}")
print(f"Enriched with w2d_context: {len(enriched)}")

if enriched:
    e = enriched[0]
    print(f"\nFirst enriched entity:")
    print(f"  ID: {e.get('entity_id')}")
    print(f"  Source record index: {e.get('source_record_index')}")
    ctx = e.get('w2d_context', {})
    print(f"  W2D Context:")
    print(f"    Layer: {ctx.get('layer')}")
    print(f"    Color: {ctx.get('color')}")
    print(f"    Units: {ctx.get('units')}")
    print(f"    Source app: {ctx.get('source_application')}")
