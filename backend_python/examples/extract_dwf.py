#!/usr/bin/env python3
"""
Sample DWF extraction command.

Demonstrates how to use the DWF extractor to parse DWF/DWFx files
and generate structured JSON output.
"""

import sys
import argparse
import json
from pathlib import Path

# Add backend_python to path to import extractor
sys.path.insert(0, str(Path(__file__).parent.parent))

from extractor import DWFExtractor


def main():
    """Main entry point for sample extraction."""
    parser = argparse.ArgumentParser(
        description="Extract and analyze DWF/DWFx files"
    )
    
    parser.add_argument(
        'dwf_file',
        help='Path to DWF or DWFx file'
    )
    
    parser.add_argument(
        '-o', '--output',
        default=None,
        help='Output JSON file (default: <input>_extracted.json)'
    )
    
    parser.add_argument(
        '-v', '--verbose',
        action='store_true',
        help='Enable verbose logging'
    )
    
    parser.add_argument(
        '--log-file',
        default=None,
        help='Path to log file'
    )
    
    args = parser.parse_args()
    
    # Validate input file
    input_path = Path(args.dwf_file)
    if not input_path.exists():
        print(f"Error: File not found: {args.dwf_file}", file=sys.stderr)
        sys.exit(1)
    
    # Determine output path
    if args.output:
        output_path = args.output
    else:
        output_path = str(input_path.parent / f"{input_path.stem}_extracted.json")
    
    # Create extractor
    extractor = DWFExtractor(log_file=args.log_file)
    
    print(f"\n{'='*70}")
    print(f"DWF Extraction Tool")
    print(f"{'='*70}")
    print(f"\nInput File: {input_path.absolute()}")
    print(f"Output File: {output_path}")
    
    try:
        # Extract
        print(f"\nExtracting {input_path.name}...")
        result = extractor.extract(str(input_path))
        
        # Display results
        print(f"\n{'='*70}")
        print(f"Extraction Results")
        print(f"{'='*70}")
        
        print(f"\nFile Metadata:")
        print(f"  Format: {result.file_metadata.file_format}")
        print(f"  Is Container: {result.file_metadata.is_container}")
        print(f"  File Size: {result.file_metadata.file_size_bytes:,} bytes")
        print(f"  Extracted Files: {result.file_metadata.extracted_files_count}")
        
        print(f"\nDrawing Sheets: {len(result.sheets)}")
        for sheet in result.sheets:
            print(f"  - {sheet.sheet_name}")
            print(f"    Type: {sheet.section_type}")
            print(f"    Resources: {sheet.total_resources}")
            print(f"      W2D: {len(sheet.w2d_files)}, Fonts: {len(sheet.font_files)}, " +
                  f"Images: {len(sheet.image_files)}")
        
        print(f"\nResources Summary:")
        print(f"  Total Resources: {result.total_resources}")
        for resource_type, count in result.resource_type_counts.items():
            print(f"    {resource_type}: {count}")
        
        print(f"\nRelationships Discovered: {result.relationships_discovered}")
        print(f"Unique Namespaces: {len(result.unique_namespaces)}")
        for namespace in result.unique_namespaces:
            print(f"  - {namespace}")
        
        print(f"\nGeometry Sources (W2D): {len(result.geometry_sources)}")
        for w2d in result.geometry_sources[:5]:  # Show first 5
            print(f"  - {w2d}")
        if len(result.geometry_sources) > 5:
            print(f"  ... and {len(result.geometry_sources) - 5} more")
        
        if result.errors:
            print(f"\nErrors ({len(result.errors)}):")
            for error in result.errors:
                print(f"  - {error}")
        
        if result.warnings:
            print(f"\nWarnings ({len(result.warnings)}):")
            for warning in result.warnings:
                print(f"  - {warning}")
        
        print(f"\nDuration: {result.extraction_duration_ms:.2f}ms")
        
        # Save result
        print(f"\nSaving to: {output_path}")
        extractor.save_result(output_path)
        
        print(f"\n{'='*70}")
        print(f"Extraction completed successfully!")
        print(f"{'='*70}\n")
        
        return 0
        
    except Exception as e:
        print(f"\nError during extraction: {e}", file=sys.stderr)
        if args.verbose:
            import traceback
            traceback.print_exc()
        return 1


if __name__ == '__main__':
    sys.exit(main())
