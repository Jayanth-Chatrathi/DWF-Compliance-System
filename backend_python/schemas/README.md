# Spatial Output Schemas

This folder contains schema contracts for the current spatial pipeline outputs.

- `page_semantic.schema.json`: schema for `semantic/page_semantic.json`
- `building_spatial_model.schema.json`: schema for `building_spatial_model.json`
- `regulation_rules.schema.json`: schema for OCR-derived regulation thresholds/rule overrides

These schemas are permissive (`additionalProperties: true`) to allow forward-compatible enrichment while keeping core required fields explicit.
