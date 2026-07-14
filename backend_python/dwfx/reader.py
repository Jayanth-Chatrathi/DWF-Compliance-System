#!/usr/bin/env python3
"""
DWFx Container Reader - Sample Usage

Demonstrates how to discover and analyze DWFx files.
"""

import argparse
import sys
from pathlib import Path

from dwfx import DWFxReader


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Discover and analyze DWFx container structure"
    )
    parser.add_argument('dwfx_file', help='Path to DWFx file')
    parser.add_argument('-o', '--output', help='Output JSON file')
    parser.add_argument('-v', '--verbose', action='store_true', help='Verbose output')
    parser.add_argument('--log-file', help='Log file path')
    
    args = parser.parse_args()
    
    # Validate input
    input_path = Path(args.dwfx_file)
    if not input_path.exists():
        print(f"Error: File not found: {args.dwfx_file}", file=sys.stderr)
        return 1
    
    # Create reader with optional logging
    reader = DWFxReader(log_file=args.log_file)
    
    print("=" * 70)
    print("DWFx Container Reader")
    print("=" * 70)
    print()
    
    try:
        # Discover
        print(f"Analyzing: {input_path.name}")
        document = reader.discover(str(input_path))
        
        # Display results
        print()
        print("=" * 70)
        print("Archive Contents")
        print("=" * 70)
        print()
        
        print("File Information:")
        print(f"  Path: {document.file_path}")
        print(f"  Size: {document.file_size_bytes:,} bytes "
              f"({document.file_size_bytes / (1024*1024):.2f} MB)")
        print()
        
        print("Discovery Statistics:")
        print(f"  Total Files: {document.total_files}")
        print(f"  XML Files: {document.xml_files_found}")
        print(f"  Discovery Time: {document.discovery_time_ms}ms")
        print()
        
        print("Resources:")
        print(f"  Total: {document.total_resources_count}")
        print(f"  By Type:")
        for res_type, count in sorted(document.resource_types.items()):
            print(f"    {res_type}: {count}")
        print()
        
        print("Compression:")
        print(f"  Uncompressed: {document.total_uncompressed_size:,} bytes")
        print(f"  Compressed: {document.total_compressed_size:,} bytes")
        print(f"  Ratio: {document.compression_ratio:.3f}")
        print()
        
        print("Geometry Files (W2D):")
        if document.geometry_files:
            for i, w2d_file in enumerate(document.geometry_files[:10], 1):
                print(f"  {i}. {w2d_file}")
            if len(document.geometry_files) > 10:
                print(f"  ... and {len(document.geometry_files) - 10} more")
        else:
            print("  (None found)")
        print()
        
        print("Drawing Sheets:")
        if document.sheets:
            for sheet in document.sheets:
                print(f"  - {sheet.name}")
                print(f"    Type: {sheet.section_type}")
                print(f"    Resources: {sheet.total_resources}")
                if sheet.w2d_files:
                    print(f"      W2D: {len(sheet.w2d_files)}")
                if sheet.font_files:
                    print(f"      Fonts: {len(sheet.font_files)}")
                if sheet.image_files:
                    print(f"      Images: {len(sheet.image_files)}")
        else:
            print("  (No sheets found in manifest)")
        print()
        
        # Save JSON if requested
        if args.output:
            output_path = Path(args.output)
            document.to_json_file(str(output_path))
            print(f"Results saved to: {output_path}")
            print()
        
        # Show errors if any
        if document.errors:
            print("Warnings/Errors:")
            for error in document.errors:
                print(f"  - {error}")
            print()
        
        print("=" * 70)
        print("Discovery completed successfully!")
        print("=" * 70)
        
        return 0
        
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        if args.verbose:
            import traceback
            traceback.print_exc()
        return 1


if __name__ == '__main__':
    sys.exit(main())
