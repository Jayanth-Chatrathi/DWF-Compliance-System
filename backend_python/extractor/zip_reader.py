"""
ZIP container reader for DWFx files.

Handles opening and extracting contents from DWFx ZIP containers.
"""

import zipfile
from pathlib import Path
from typing import List, Dict, Optional
import tempfile


class ZipReader:
    """Reads and extracts DWFx ZIP containers."""

    def __init__(self, file_path: str):
        """
        Initialize ZIP reader.
        
        Args:
            file_path: Path to DWFx/ZIP file
            
        Raises:
            FileNotFoundError: If file doesn't exist
            zipfile.BadZipFile: If file is not a valid ZIP
        """
        self.file_path = Path(file_path)
        
        if not self.file_path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        
        # Validate ZIP format
        if not zipfile.is_zipfile(file_path):
            raise zipfile.BadZipFile(f"File is not a valid ZIP archive: {file_path}")
        
        self.zip_file = zipfile.ZipFile(file_path, 'r')
        self.file_size = self.file_path.stat().st_size

    def get_file_list(self) -> List[str]:
        """Get list of all files in ZIP archive."""
        return self.zip_file.namelist()

    def get_file_info(self, filename: str) -> Dict:
        """
        Get detailed info about a file in the archive.
        
        Args:
            filename: Name of file in archive
            
        Returns:
            Dictionary with file info (size, compressed_size, compression_type, etc.)
        """
        try:
            info = self.zip_file.getinfo(filename)
            return {
                'filename': filename,
                'size_uncompressed': info.file_size,
                'size_compressed': info.compress_size,
                'compression_type': info.compress_type,  # 0=stored, 8=deflate
                'crc': info.CRC,
                'created_date': f"{info.date_time[0]}-{info.date_time[1]:02d}-{info.date_time[2]:02d}",
            }
        except KeyError:
            raise ValueError(f"File not found in archive: {filename}")

    def read_file(self, filename: str) -> bytes:
        """
        Read file content from ZIP archive.
        
        Args:
            filename: Name of file in archive
            
        Returns:
            File content as bytes
        """
        try:
            return self.zip_file.read(filename)
        except KeyError:
            raise ValueError(f"File not found in archive: {filename}")

    def read_text_file(self, filename: str, encoding: str = 'utf-8') -> str:
        """
        Read text file content from ZIP archive.
        
        Args:
            filename: Name of file in archive
            encoding: Text encoding
            
        Returns:
            File content as string
        """
        content = self.read_file(filename)
        return content.decode(encoding)

    def extract_to_directory(self, destination: str) -> List[str]:
        """
        Extract all files from ZIP to destination directory.
        
        Args:
            destination: Directory to extract files to
            
        Returns:
            List of extracted file paths
        """
        dest_path = Path(destination)
        dest_path.mkdir(parents=True, exist_ok=True)
        
        extracted_files = []
        for member in self.zip_file.namelist():
            extracted_path = self.zip_file.extract(member, destination)
            extracted_files.append(extracted_path)
        
        return extracted_files

    def extract_xml_files(self) -> Dict[str, str]:
        """
        Extract all XML files from archive into memory.
        
        Returns:
            Dictionary mapping filename -> content
        """
        xml_files = {}
        for filename in self.get_file_list():
            if filename.lower().endswith('.xml'):
                try:
                    xml_files[filename] = self.read_text_file(filename)
                except Exception:
                    # Skip files that can't be read as text
                    pass
        
        return xml_files

    def get_compression_stats(self) -> Dict:
        """
        Get compression statistics for the archive.
        
        Returns:
            Dictionary with compression info
        """
        total_uncompressed = 0
        total_compressed = 0
        
        for info in self.zip_file.infolist():
            total_uncompressed += info.file_size
            total_compressed += info.compress_size
        
        compression_ratio = (
            (total_uncompressed - total_compressed) / total_uncompressed * 100
            if total_uncompressed > 0 else 0
        )
        
        return {
            'total_files': len(self.zip_file.namelist()),
            'total_uncompressed_bytes': total_uncompressed,
            'total_compressed_bytes': total_compressed,
            'compression_ratio_percent': compression_ratio,
            'archive_size_bytes': self.file_size,
        }

    def close(self) -> None:
        """Close the ZIP file."""
        if self.zip_file:
            self.zip_file.close()

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.close()
