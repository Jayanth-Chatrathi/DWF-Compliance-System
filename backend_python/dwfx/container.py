"""
DWFx Container Reader - Low-level archive discovery without heavy parsing.
"""

import zipfile
import logging
import re
import time
from pathlib import Path
from typing import Optional, Dict, List, Tuple
from io import BytesIO

from .models import DWFDocument, Sheet, Resource, ResourceType


class DWFxReader:
    """Reads and discovers contents of a DWFx (ZIP-based) container."""
    
    def __init__(self, log_file: Optional[str] = None):
        """
        Initialize DWFx reader.
        
        Args:
            log_file: Optional path to write debug logs
        """
        self.logger = self._setup_logging(log_file)
        self.zip_file: Optional[zipfile.ZipFile] = None
        self.file_path: Optional[str] = None
    
    def _setup_logging(self, log_file: Optional[str]) -> logging.Logger:
        """Set up logging for discovery operations."""
        logger = logging.getLogger("dwfx_reader")
        logger.setLevel(logging.DEBUG)
        
        # Console handler (INFO level)
        if not logger.handlers:
            console_handler = logging.StreamHandler()
            console_handler.setLevel(logging.INFO)
            formatter = logging.Formatter(
                "[%(asctime)s] %(levelname)-8s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S"
            )
            console_handler.setFormatter(formatter)
            logger.addHandler(console_handler)
        
        # File handler (DEBUG level) if specified
        if log_file:
            file_handler = logging.FileHandler(log_file, mode='a')
            file_handler.setLevel(logging.DEBUG)
            formatter = logging.Formatter(
                "[%(asctime)s] %(levelname)-8s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S"
            )
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        
        return logger
    
    def discover(self, file_path: str) -> DWFDocument:
        """
        Discover and analyze a DWFx file.
        
        Args:
            file_path: Path to the .dwfx file
            
        Returns:
            DWFDocument with discovered contents
            
        Raises:
            FileNotFoundError: If file doesn't exist
            zipfile.BadZipFile: If file is not a valid ZIP
        """
        start_time = time.time()
        self.file_path = file_path
        document = DWFDocument(
            file_path=file_path,
            file_size_bytes=0
        )
        
        try:
            # Validate file
            file_path_obj = Path(file_path)
            if not file_path_obj.exists():
                raise FileNotFoundError(f"File not found: {file_path}")
            
            document.file_size_bytes = file_path_obj.stat().st_size
            document.metadata["filename"] = file_path_obj.name
            
            self.logger.info(f"Discovering DWFx: {file_path_obj.name}")
            
            # Open ZIP archive
            with zipfile.ZipFile(file_path, 'r') as zf:
                self.zip_file = zf
                
                # List all files
                self._discover_files(zf, document)
                
                # Parse manifest to find sheets
                self._parse_manifest(zf, document)
                
                # Identify relationships
                self._parse_relationships(zf, document)
                
                # Extract metadata
                self._extract_metadata(zf, document)
            
            # Calculate discovery time
            duration_ms = (time.time() - start_time) * 1000
            document.discovery_time_ms = round(duration_ms, 2)
            
            self.logger.info(
                f"Discovery completed in {document.discovery_time_ms}ms: "
                f"{document.total_sheets} sheets, "
                f"{document.total_resources_count} resources"
            )
            
            return document
            
        except FileNotFoundError as e:
            document.errors.append(str(e))
            self.logger.error(f"File error: {e}")
            raise
        except zipfile.BadZipFile as e:
            document.errors.append(f"Invalid ZIP file: {e}")
            self.logger.error(f"Invalid ZIP: {e}")
            raise
        except Exception as e:
            document.errors.append(f"Discovery error: {e}")
            self.logger.error(f"Discovery error: {e}")
            raise
        finally:
            if self.zip_file:
                self.zip_file.close()
    
    def _discover_files(self, zf: zipfile.ZipFile, doc: DWFDocument) -> None:
        """Discover and classify all files in archive."""
        file_list = zf.namelist()
        doc.total_files = len(file_list)
        
        self.logger.debug(f"Archive contains {doc.total_files} files")
        
        xml_count = 0
        w2d_count = 0
        
        for filename in file_list:
            # Classify file
            resource_type = self._classify_file(filename)
            
            # Get file info
            info = zf.getinfo(filename)
            size_uncompressed = info.file_size
            size_compressed = info.compress_size
            compression_method = self._get_compression_method(info.compress_type)
            
            # Determine MIME type
            mime_type = self._get_mime_type(filename)
            
            # Create resource
            resource = Resource(
                filename=filename,
                resource_type=resource_type,
                mime_type=mime_type,
                size_bytes=size_uncompressed,
                compressed_bytes=size_compressed,
                compression_method=compression_method,
            )
            
            doc.resources.append(resource)
            
            # Count by type
            if resource_type == ResourceType.W2D:
                w2d_count += 1
                doc.geometry_files.append(filename)
            elif resource_type == ResourceType.METADATA:
                xml_count += 1
            
            self.logger.debug(
                f"File: {filename} -> {resource_type.value} "
                f"({size_uncompressed} bytes)"
            )
        
        doc.xml_files_found = xml_count
        self.logger.info(
            f"Discovered: {len(doc.resources)} files, "
            f"{xml_count} XML, {w2d_count} W2D"
        )
    
    def _classify_file(self, filename: str) -> ResourceType:
        """Classify a file based on name and path."""
        lower_name = filename.lower()
        
        # Check by extension
        if lower_name.endswith('.w2d'):
            return ResourceType.W2D
        elif lower_name.endswith(('.ttf', '.otf', '.fon', '.pfb', '.pfm')):
            return ResourceType.FONT
        elif lower_name.endswith(('.rels')):
            return ResourceType.RELATIONSHIP
        elif lower_name == 'manifest.xml' or lower_name == 'docprops/metadata.xml':
            return ResourceType.MANIFEST
        elif lower_name.endswith(('.xml', '.dsd')):
            return ResourceType.METADATA
        elif lower_name.endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tiff')):
            return ResourceType.IMAGE
        
        # Default
        return ResourceType.UNKNOWN
    
    def _get_mime_type(self, filename: str) -> Optional[str]:
        """Get MIME type for file."""
        lower_name = filename.lower()
        
        mime_types = {
            '.w2d': 'application/x-w2d',
            '.xml': 'application/xml',
            '.dsd': 'application/x-dsd',
            '.rels': 'application/vnd.openxmlformats-package.relationships+xml',
            '.ttf': 'font/ttf',
            '.otf': 'font/otf',
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.gif': 'image/gif',
            '.bmp': 'image/bmp',
        }
        
        for ext, mime in mime_types.items():
            if lower_name.endswith(ext):
                return mime
        
        return None
    
    def _get_compression_method(self, compress_type: int) -> str:
        """Get human-readable compression method name."""
        methods = {
            0: "stored",
            1: "shrunk",
            2: "reduced_1",
            3: "reduced_2",
            4: "reduced_3",
            5: "reduced_4",
            6: "imploded",
            8: "deflated",
            9: "deflate64",
            10: "pkware_dcl",
            14: "lzma",
            18: "bzip2",
            19: "lz77",
            97: "wavpack",
        }
        return methods.get(compress_type, f"unknown({compress_type})")
    
    def _parse_manifest(self, zf: zipfile.ZipFile, doc: DWFDocument) -> None:
        """Parse manifest.xml to discover sheets."""
        try:
            if 'manifest.xml' not in zf.namelist():
                self.logger.debug("No manifest.xml found")
                return
            
            content = zf.read('manifest.xml').decode('utf-8')
            self.logger.debug("Parsing manifest.xml for sheets")
            
            # Simple regex-based extraction (no full XML parsing)
            # Look for Section elements
            section_pattern = r'<dwf:Section[^>]*>'
            sections = re.findall(section_pattern, content)
            
            if sections:
                self.logger.info(f"Found {len(sections)} sections in manifest")
                # For now, just log that we found sections
                # Detailed parsing of sheet names would require more sophisticated XML parsing
        
        except Exception as e:
            doc.errors.append(f"Manifest parsing error: {e}")
            self.logger.error(f"Error parsing manifest: {e}")
    
    def _parse_relationships(self, zf: zipfile.ZipFile, doc: DWFDocument) -> None:
        """Discover .rels (relationship) files."""
        try:
            rels_files = [f for f in zf.namelist() if f.endswith('.rels')]
            
            if rels_files:
                self.logger.info(f"Found {len(rels_files)} relationship files")
                for rels_file in rels_files:
                    self.logger.debug(f"Relationship file: {rels_file}")
        
        except Exception as e:
            doc.errors.append(f"Relationship parsing error: {e}")
            self.logger.error(f"Error parsing relationships: {e}")
    
    def _extract_metadata(self, zf: zipfile.ZipFile, doc: DWFDocument) -> None:
        """Extract archive-level metadata."""
        try:
            # Check for docProps
            if 'docProps/metadata.xml' in zf.namelist():
                try:
                    content = zf.read('docProps/metadata.xml').decode('utf-8')
                    self.logger.debug("Found docProps metadata")
                except Exception as e:
                    self.logger.debug(f"Could not read docProps: {e}")
            
            # Get zip comment
            if zf.comment:
                doc.metadata["comment"] = zf.comment.decode('utf-8', errors='ignore')
        
        except Exception as e:
            self.logger.debug(f"Error extracting metadata: {e}")
    
    def list_files(self) -> List[str]:
        """Get list of all files in current archive."""
        if self.zip_file is None:
            raise RuntimeError("No archive open")
        return self.zip_file.namelist()
    
    def read_file(self, filename: str) -> bytes:
        """Read raw file content from archive."""
        if self.zip_file is None:
            raise RuntimeError("No archive open")
        return self.zip_file.read(filename)
    
    def read_text_file(self, filename: str, encoding: str = 'utf-8') -> str:
        """Read text file from archive."""
        if self.zip_file is None:
            raise RuntimeError("No archive open")
        return self.zip_file.read(filename).decode(encoding)
    
    @staticmethod
    def is_dwfx(file_path: str) -> bool:
        """Check if file is a valid DWFx (ZIP) archive."""
        try:
            return zipfile.is_zipfile(file_path)
        except Exception:
            return False
