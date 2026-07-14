# DWF Extraction Integration Guide

This guide explains how to integrate the DWF extraction intelligence layer with the existing backend system.

## Quick Integration Examples

### 1. Python Flask/FastAPI Route Integration

```python
from flask import Flask, request, jsonify
from pathlib import Path
from extractor import DWFExtractor, ExtractionResult

app = Flask(__name__)

@app.route('/api/extract', methods=['POST'])
def extract_dwf():
    """Extract DWF/DWFx file and return structured data."""
    
    if 'file' not in request.files:
        return {'error': 'No file provided'}, 400
    
    file = request.files['file']
    file_path = Path(f"uploads/{file.filename}")
    file.save(file_path)
    
    try:
        # Create extractor with logging
        extractor = DWFExtractor(log_file="extraction.log")
        
        # Extract
        result = extractor.extract(str(file_path))
        
        # Return as JSON
        return result.to_dict(), 200
        
    except Exception as e:
        return {'error': str(e)}, 500
    finally:
        file_path.unlink()  # Cleanup
```

### 2. LangGraph Workflow Integration

```python
from langgraph.graph import StateGraph
from extractor import DWFExtractor
from typing import Any

class ExtractionState(TypedDict):
    """State for DWF extraction in workflow."""
    file_path: str
    extraction_result: Optional[dict]
    sheets: list
    resources: list
    geometry_files: list
    errors: list

def extract_dwf_node(state: ExtractionState) -> ExtractionState:
    """Node to extract DWF file in LangGraph workflow."""
    
    extractor = DWFExtractor(log_file="workflow_extraction.log")
    result = extractor.extract(state["file_path"])
    
    return {
        **state,
        "extraction_result": result.to_dict(),
        "sheets": [s.sheet_name for s in result.sheets],
        "resources": len(result.resources),
        "geometry_files": result.geometry_sources,
        "errors": result.errors
    }

# Build workflow
workflow = StateGraph(ExtractionState)
workflow.add_node("extract", extract_dwf_node)
# ... add other nodes ...
```

### 3. Database Integration

```python
from extractor import DWFExtractor
import sqlite3
from datetime import datetime

def extract_and_store(file_path: str, db_connection: sqlite3.Connection):
    """Extract DWF and store results in database."""
    
    extractor = DWFExtractor()
    result = extractor.extract(file_path)
    
    cursor = db_connection.cursor()
    
    # Store extraction metadata
    cursor.execute("""
        INSERT INTO dwf_extractions 
        (filename, format, size_bytes, sheet_count, resource_count, 
         extracted_at, extraction_time_ms)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        result.file_metadata.filename,
        result.file_metadata.file_format,
        result.file_metadata.file_size_bytes,
        len(result.sheets),
        result.total_resources,
        datetime.now(),
        result.extraction_duration_ms
    ))
    
    extraction_id = cursor.lastrowid
    
    # Store sheets
    for sheet in result.sheets:
        cursor.execute("""
            INSERT INTO dwf_sheets 
            (extraction_id, sheet_name, section_type, resource_count)
            VALUES (?, ?, ?, ?)
        """, (
            extraction_id,
            sheet.sheet_name,
            sheet.section_type,
            len(sheet.resources)
        ))
    
    # Store resources
    for resource in result.resources:
        cursor.execute("""
            INSERT INTO dwf_resources 
            (extraction_id, filename, resource_type, mime_type, size_bytes)
            VALUES (?, ?, ?, ?, ?)
        """, (
            extraction_id,
            resource.filename,
            resource.resource_type.value,
            resource.mime_type,
            resource.size_bytes
        ))
    
    db_connection.commit()
    return extraction_id
```

### 4. Batch Processing

```python
from pathlib import Path
from extractor import DWFExtractor

def batch_extract(directory: Path, output_dir: Path):
    """Extract all DWF files in a directory."""
    
    extractor = DWFExtractor(log_file="batch_extraction.log")
    
    results = {}
    for dwf_file in directory.glob("*.dwf*"):
        try:
            result = extractor.extract(str(dwf_file))
            
            # Save to JSON
            output_file = output_dir / f"{dwf_file.stem}_extraction.json"
            result.to_json_file(str(output_file))
            
            results[dwf_file.name] = {
                "status": "success",
                "sheets": len(result.sheets),
                "resources": result.total_resources,
                "duration_ms": result.extraction_duration_ms
            }
            
        except Exception as e:
            results[dwf_file.name] = {
                "status": "error",
                "error": str(e)
            }
    
    return results
```

### 5. Streaming/Real-time Processing

```python
from extractor import DWFExtractor
from extractor.logging_config import setup_extraction_logger
import logging

def extract_with_callbacks(file_path: str, callbacks: dict):
    """Extract with callbacks for progress tracking."""
    
    logger = setup_extraction_logger(level=logging.DEBUG)
    
    class CallbackLogger(logging.Handler):
        def emit(self, record):
            if 'Sheet discovered' in record.getMessage():
                callbacks.get('on_sheet', lambda x: None)(record.getMessage())
            elif 'Resource classified' in record.getMessage():
                callbacks.get('on_resource', lambda x: None)(record.getMessage())
    
    logger.addHandler(CallbackLogger())
    
    extractor = DWFExtractor()
    result = extractor.extract(file_path)
    
    callbacks.get('on_complete', lambda x: None)(result.to_dict())
    
    return result
```

## Data Mapping Examples

### Mapping to Agent State

```python
def extraction_to_agent_state(extraction_result):
    """Convert extraction result to agent state."""
    return {
        "file_format": extraction_result.file_metadata.file_format,
        "sheets": [
            {
                "name": s.sheet_name,
                "id": s.sheet_id,
                "type": s.section_type,
                "resource_count": s.total_resources,
                "w2d_count": len(s.w2d_files),
                "font_count": len(s.font_files),
                "image_count": len(s.image_files)
            }
            for s in extraction_result.sheets
        ],
        "resources": [
            {
                "filename": r.filename,
                "type": r.resource_type.value,
                "mime": r.mime_type,
                "size": r.size_bytes
            }
            for r in extraction_result.resources
        ],
        "namespaces": extraction_result.unique_namespaces,
        "relationships": extraction_result.relationships_discovered,
        "geometry_files": extraction_result.geometry_sources,
        "extraction_time_ms": extraction_result.extraction_duration_ms
    }
```

### Mapping to API Response

```python
def extraction_to_api_response(extraction_result):
    """Convert extraction to API response format."""
    return {
        "success": len(extraction_result.errors) == 0,
        "file": {
            "name": extraction_result.file_metadata.filename,
            "format": extraction_result.file_metadata.file_format,
            "size_mb": extraction_result.file_metadata.file_size_bytes / (1024 * 1024),
            "is_container": extraction_result.file_metadata.is_container
        },
        "extraction": {
            "sheets": len(extraction_result.sheets),
            "resources": extraction_result.total_resources,
            "resources_by_type": extraction_result.resource_type_counts,
            "duration_ms": extraction_result.extraction_duration_ms,
            "namespaces": extraction_result.unique_namespaces
        },
        "geometry": {
            "w2d_files": extraction_result.geometry_sources,
            "w2d_count": len(extraction_result.geometry_sources)
        },
        "errors": extraction_result.errors,
        "warnings": extraction_result.warnings
    }
```

## Error Handling

```python
from extractor import DWFExtractor
from pathlib import Path

def robust_extraction(file_path: str) -> dict:
    """Extract with comprehensive error handling."""
    
    try:
        # Validate input
        file_path = Path(file_path)
        if not file_path.exists():
            return {
                "success": False,
                "error": f"File not found: {file_path}",
                "code": "FILE_NOT_FOUND"
            }
        
        if file_path.suffix.lower() not in ['.dwf', '.dwfx']:
            return {
                "success": False,
                "error": f"Invalid file type: {file_path.suffix}",
                "code": "INVALID_FORMAT"
            }
        
        # Extract
        extractor = DWFExtractor()
        result = extractor.extract(str(file_path))
        
        # Check for extraction errors
        if result.errors:
            return {
                "success": False,
                "error": "Extraction completed with errors",
                "errors": result.errors,
                "code": "EXTRACTION_ERRORS",
                "data": result.to_dict()  # Partial results
            }
        
        return {
            "success": True,
            "data": result.to_dict()
        }
        
    except FileNotFoundError as e:
        return {
            "success": False,
            "error": str(e),
            "code": "FILE_ERROR"
        }
    except zipfile.BadZipFile as e:
        return {
            "success": False,
            "error": "Corrupted or invalid DWF file",
            "code": "BAD_ZIP",
            "details": str(e)
        }
    except Exception as e:
        return {
            "success": False,
            "error": f"Unexpected error: {str(e)}",
            "code": "UNKNOWN_ERROR"
        }
```

## Performance Optimization

```python
from extractor import DWFExtractor
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

def parallel_extraction(file_paths: list, max_workers: int = 4):
    """Extract multiple files in parallel."""
    
    def extract_file(path):
        try:
            extractor = DWFExtractor()
            return path, extractor.extract(path).to_dict()
        except Exception as e:
            return path, {"error": str(e)}
    
    results = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        for file_path, result in executor.map(extract_file, file_paths):
            results[file_path] = result
    
    return results
```

## Monitoring & Metrics

```python
from extractor import DWFExtractor
from datetime import datetime
import json

def extract_with_metrics(file_path: str) -> dict:
    """Extract and capture performance metrics."""
    
    start_time = datetime.now()
    
    extractor = DWFExtractor()
    result = extractor.extract(file_path)
    
    metrics = {
        "timestamp": start_time.isoformat(),
        "file_size_mb": result.file_metadata.file_size_bytes / (1024 * 1024),
        "extracted_files": result.file_metadata.extracted_files_count,
        "sheets_found": len(result.sheets),
        "resources_found": result.total_resources,
        "extraction_ms": result.extraction_duration_ms,
        "relationships": result.relationships_discovered,
        "namespaces": len(result.unique_namespaces),
        "throughput_mb_per_sec": (
            result.file_metadata.file_size_bytes / (1024 * 1024) / 
            (result.extraction_duration_ms / 1000)
        ),
        "errors": len(result.errors),
        "warnings": len(result.warnings)
    }
    
    # Log metrics
    with open("extraction_metrics.jsonl", "a") as f:
        f.write(json.dumps(metrics) + "\n")
    
    return {
        "result": result.to_dict(),
        "metrics": metrics
    }
```

## Configuration Examples

```python
# config.py
from pathlib import Path

class ExtractionConfig:
    """Configuration for DWF extraction."""
    
    # Logging
    LOG_LEVEL = "INFO"
    LOG_FILE = "extraction.log"
    LOG_MAX_BYTES = 10 * 1024 * 1024  # 10MB
    LOG_BACKUP_COUNT = 5
    
    # Processing
    TEMP_DIR = Path("temp/extractions")
    OUTPUT_DIR = Path("output/extractions")
    
    # Limits
    MAX_FILE_SIZE = 100 * 1024 * 1024  # 100MB
    TIMEOUT_SECONDS = 30
    
    # Features
    ENABLE_RELATIONSHIP_DISCOVERY = True
    ENABLE_NAMESPACE_ANALYSIS = True
    EXTRACT_GEOMETRY_SOURCES = True
```

## Testing Integration

```python
# test_integration.py
import unittest
from extractor import DWFExtractor
from pathlib import Path

class TestExtractionIntegration(unittest.TestCase):
    
    def setUp(self):
        self.test_file = Path("test_data/sample.dwfx")
        self.extractor = DWFExtractor()
    
    def test_extract_returns_valid_result(self):
        result = self.extractor.extract(str(self.test_file))
        self.assertIsNotNone(result.file_metadata)
        self.assertGreater(len(result.sheets), 0)
    
    def test_json_serialization(self):
        result = self.extractor.extract(str(self.test_file))
        json_data = result.to_dict()
        self.assertIn("file_metadata", json_data)
        self.assertIn("sheets", json_data)
```

## Deployment Checklist

- [ ] Copy `backend_python/extractor/` to production
- [ ] Verify Python 3.7+ available
- [ ] No external dependencies required
- [ ] Set up logging directory with proper permissions
- [ ] Configure output directory for JSON results
- [ ] Add error monitoring for extraction failures
- [ ] Set up metrics collection (optional)
- [ ] Test with sample DWF files
- [ ] Integrate with API routes
- [ ] Connect to LangGraph workflow
- [ ] Add compliance verification layer

## Next Steps

1. **Immediate**: Integrate extraction endpoint with API
2. **Short-term**: Connect to LangGraph compliance workflow
3. **Medium-term**: Add W2D geometry parser
4. **Long-term**: Add binary DWF format support
