"""
Main DWF/DWFx extractor orchestrating the extraction pipeline.

Coordinates ZIP reading, XML parsing, manifest analysis, and relationship extraction.
"""

import time
from pathlib import Path
from typing import Optional, Dict, List
import zipfile
from .zip_reader import ZipReader
from .descriptor_parser import DescriptorParser
from .xml_parser import XMLParser
from .manifest_parser import ManifestParser
from .relationship_parser import RelationshipParser
from .logging_config import setup_extraction_logger, ExtractionLogger
from .models import FileMetadata, ExtractionResult, Resource, ResourceType
from .w2d_parser import W2DParser


class DWFExtractor:
    """Main extractor for DWF/DWFx files."""

    def __init__(self, log_file: Optional[str] = None):
        """
        Initialize DWF extractor.
        
        Args:
            log_file: Optional path to log file
        """
        self.logger = setup_extraction_logger(log_file=log_file)
        self.ext_logger = ExtractionLogger(self.logger)
        self.result: Optional[ExtractionResult] = None

    def extract(self, file_path: str) -> ExtractionResult:
        """
        Extract DWF/DWFx file and return structured result.
        
        Args:
            file_path: Path to DWF/DWFx file
            
        Returns:
            ExtractionResult with file metadata, sheets, and resources
            
        Raises:
            FileNotFoundError: If file doesn't exist
            ValueError: If file format is not supported
        """
        start_time = time.time()
        file_path_obj = Path(file_path)
        
        if not file_path_obj.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        
        self.ext_logger.extraction_started(file_path)
        
        try:
            # Create file metadata
            file_metadata = FileMetadata(
                filename=file_path_obj.name,
                file_path=str(file_path_obj.absolute()),
                file_size_bytes=file_path_obj.stat().st_size,
                file_format=self._detect_format(file_path),
                is_container=self._is_dwfx_container(file_path),
            )
            
            # Initialize result
            result = ExtractionResult(file_metadata=file_metadata)
            
            # Check if it's a DWFx container
            if file_metadata.is_container:
                result = self._extract_dwfx(file_path, result)
            else:
                self.ext_logger.extraction_warning(
                    "DWF format extraction not fully implemented. Only DWFx (ZIP containers) supported."
                )
            
            # Calculate duration
            duration_ms = (time.time() - start_time) * 1000
            result.extraction_duration_ms = duration_ms
            
            self.ext_logger.extraction_completed(file_path, duration_ms)
            self.result = result
            
            return result
            
        except Exception as e:
            duration_ms = (time.time() - start_time) * 1000
            error_msg = f"Extraction failed: {str(e)}"
            self.ext_logger.extraction_error(error_msg)
            
            # Return result with error
            result = ExtractionResult(
                file_metadata=FileMetadata(
                    filename=file_path_obj.name,
                    file_path=str(file_path_obj.absolute()),
                    file_size_bytes=file_path_obj.stat().st_size,
                    file_format=self._detect_format(file_path),
                    is_container=False,
                ),
                errors=[error_msg]
            )
            result.extraction_duration_ms = duration_ms
            self.result = result
            
            return result

    def _detect_format(self, file_path: str) -> str:
        """Detect if file is DWF or DWFx."""
        if self._is_dwfx_container(file_path):
            return "DWFx"
        return "DWF"

    @staticmethod
    def _is_dwfx_container(file_path: str) -> bool:
        """Check if file is a DWFx container (ZIP format)."""
        return zipfile.is_zipfile(file_path)

    def _extract_dwfx(self, file_path: str, result: ExtractionResult) -> ExtractionResult:
        """
        Extract DWFx container.
        
        Args:
            file_path: Path to DWFx file
            result: ExtractionResult to populate
            
        Returns:
            Updated ExtractionResult
        """
        with ZipReader(file_path) as zip_reader:
            # Get compression stats
            compression_stats = zip_reader.get_compression_stats()
            result.file_metadata.extracted_files_count = compression_stats['total_files']
            
            # Extract all XML files
            self.logger.info(f"Extracting {compression_stats['total_files']} files from container")
            xml_files = zip_reader.extract_xml_files()
            
            # Log extracted XML files
            for xml_file in xml_files.keys():
                self.ext_logger.file_discovered(xml_file, "XML", 0)
            
            # Parse manifest if it exists
            if 'manifest.xml' in xml_files:
                result = self._parse_manifest(xml_files['manifest.xml'], result)

            descriptor_parser = DescriptorParser(xml_files)
            w2d_contexts = descriptor_parser.parse_w2d_contexts()
            result.drawing_units = sorted({
                context.units for context in w2d_contexts.values() if context.units
            })
            
            # Analyze relationships
            relationship_parser = RelationshipParser(xml_files)
            graph = relationship_parser.build_relationship_graph()
            result.relationships_discovered = relationship_parser.get_relationship_stats()[
                'total_relationships'
            ]
            
            # Extract unique namespaces
            namespaces = set()
            for content in xml_files.values():
                parser = XMLParser(content)
                ns = parser.extract_namespaces(content)
                namespaces.update(ns.values())
            
            result.unique_namespaces = list(namespaces)
            
            # Identify W2D files (geometry sources)
            all_files = zip_reader.get_file_list()
            w2d_parser = W2DParser(self.logger)
            for file in all_files:
                if file.lower().endswith('.w2d'):
                    result.geometry_sources.append(file)
                    self.ext_logger.file_discovered(file, "W2D", 0)
                    try:
                        payload = zip_reader.read_file(file)
                        parse_summary = w2d_parser.parse(
                            payload,
                            context=w2d_contexts.get(file.replace('\\', '/')),
                        )
                        result.geometry_objects.extend(parse_summary.objects)
                        result.warnings.extend(parse_summary.warnings)
                    except Exception as exc:
                        result.warnings.append(f"Failed to decode geometry from {file}: {exc}")
            
            # Collect all resources
            all_resources = []
            for sheet in result.sheets:
                all_resources.extend(sheet.resources)
            result.resources = all_resources
            result.total_resources = len(all_resources)
            
            # Calculate resource type counts
            type_counts = {}
            for resource in all_resources:
                type_name = resource.resource_type.value
                type_counts[type_name] = type_counts.get(type_name, 0) + 1
            result.resource_type_counts = type_counts
        
        return result

    def _parse_manifest(self, manifest_content: str, result: ExtractionResult) -> ExtractionResult:
        """
        Parse manifest.xml and extract sheet/resource information.
        
        Args:
            manifest_content: Content of manifest.xml
            result: ExtractionResult to populate
            
        Returns:
            Updated ExtractionResult
        """
        try:
            manifest_parser = ManifestParser(manifest_content)
            
            # Parse sheets
            sheets = manifest_parser.parse_sheets()
            result.sheets = sheets
            
            # Log discovered sheets
            for sheet in sheets:
                self.ext_logger.sheet_discovered(
                    sheet.sheet_name,
                    sheet.sheet_id,
                    sheet.total_resources
                )
                
                # Log resources in sheet
                for resource in sheet.resources:
                    self.ext_logger.resource_classified(
                        resource.filename,
                        resource.resource_type.value,
                        resource.mime_type
                    )
            
            # Extract namespaces
            namespaces = manifest_parser.get_unique_namespaces()
            result.unique_namespaces.extend(namespaces)
            
            for ns in namespaces:
                self.ext_logger.namespace_found(ns, "", 1)
            
        except Exception as e:
            error_msg = f"Error parsing manifest.xml: {str(e)}"
            self.logger.error(error_msg)
            result.errors.append(error_msg)
        
        return result

    def save_result(self, output_path: str) -> None:
        """
        Save extraction result to JSON file.
        
        Args:
            output_path: Path to output JSON file
        """
        if not self.result:
            raise ValueError("No extraction result available. Call extract() first.")
        
        self.result.to_json_file(output_path)
        self.logger.info(f"Extraction result saved to: {output_path}")

    def get_result(self) -> Optional[ExtractionResult]:
        """Get the last extraction result."""
        return self.result
