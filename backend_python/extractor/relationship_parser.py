"""
Relationship parser for discovering file relationships in DWF manifests.

Analyzes manifest and descriptor files to identify how files reference each other.
"""

from typing import List, Dict, Set
from .xml_parser import XMLParser


class RelationshipParser:
    """Parses relationships between files in DWF."""

    # Keywords that indicate file references
    REFERENCE_KEYWORDS = [
        'href',          # Direct reference
        'target',        # Target reference
        'source',        # Source reference
        'sourceKey',     # Source identifier
        'modelId',       # Model reference
        'path',          # File path
        'resource',      # Resource reference
        'file',          # File reference
    ]

    def __init__(self, xml_contents: Dict[str, str]):
        """
        Initialize relationship parser.
        
        Args:
            xml_contents: Dictionary mapping filename -> XML content
        """
        self.xml_contents = xml_contents

    def parse_all_relationships(self) -> Dict[str, List[str]]:
        """
        Parse relationships from all XML files.
        
        Returns:
            Dictionary mapping filename -> list of referenced filenames
        """
        relationships = {}
        
        for filename, content in self.xml_contents.items():
            refs = self.parse_file_references(content)
            if refs:
                relationships[filename] = refs
        
        return relationships

    def parse_file_references(self, xml_content: str) -> List[str]:
        """
        Extract file references from XML content.
        
        Args:
            xml_content: XML document content
            
        Returns:
            List of referenced filenames
        """
        references = set()
        parser = XMLParser(xml_content)
        
        # Find all elements with potential reference attributes
        for keyword in self.REFERENCE_KEYWORDS:
            pattern = f'{keyword}\\s*=\\s*["\']([^"\']*)["\']'
            import re
            
            for match in re.finditer(pattern, xml_content, re.IGNORECASE):
                ref_value = match.group(1)
                
                # Extract filename from path
                filename = self._normalize_reference(ref_value)
                if filename and not self._is_url(filename):
                    references.add(filename)
        
        return list(references)

    @staticmethod
    def _normalize_reference(ref: str) -> str:
        """
        Normalize file reference to extract filename.
        
        Args:
            ref: Reference string
            
        Returns:
            Normalized filename
        """
        if not ref:
            return ""
        
        # Handle paths with slashes or backslashes
        ref = ref.replace('\\', '/')
        
        # Get filename from path
        if '/' in ref:
            parts = ref.split('/')
            ref = parts[-1]  # Get last part
        
        # Remove query parameters
        if '?' in ref:
            ref = ref.split('?')[0]
        
        return ref.lower() if ref else ""

    @staticmethod
    def _is_url(ref: str) -> bool:
        """Check if reference is a URL."""
        return ref.startswith(('http://', 'https://', 'ftp://')) or '://' in ref

    def build_relationship_graph(self) -> Dict[str, Dict[str, List[str]]]:
        """
        Build complete relationship graph.
        
        Returns:
            Dictionary with nodes and edges:
            {
                'nodes': ['file1.xml', 'file2.xml', ...],
                'edges': {
                    'file1.xml': ['file2.w2d', 'file3.png'],
                    ...
                }
            }
        """
        relationships = self.parse_all_relationships()
        
        nodes = set(self.xml_contents.keys())
        for refs in relationships.values():
            nodes.update(refs)
        
        return {
            'nodes': sorted(list(nodes)),
            'edges': relationships,
        }

    def find_referenced_files(self, filename: str) -> List[str]:
        """
        Find all files referenced by a specific file.
        
        Args:
            filename: Name of file to analyze
            
        Returns:
            List of referenced filenames
        """
        if filename not in self.xml_contents:
            return []
        
        return self.parse_file_references(self.xml_contents[filename])

    def find_file_dependents(self, filename: str) -> List[str]:
        """
        Find all files that reference a specific file.
        
        Args:
            filename: Name of file to analyze
            
        Returns:
            List of files that reference the given file
        """
        dependents = []
        relationships = self.parse_all_relationships()
        
        for file, refs in relationships.items():
            if self._normalize_reference(filename) in [
                self._normalize_reference(ref) for ref in refs
            ]:
                dependents.append(file)
        
        return dependents

    def get_relationship_stats(self) -> Dict:
        """
        Get statistics about file relationships.
        
        Returns:
            Dictionary with relationship statistics
        """
        relationships = self.parse_all_relationships()
        
        all_refs = []
        for refs in relationships.values():
            all_refs.extend(refs)
        
        return {
            'total_files': len(self.xml_contents),
            'files_with_references': len(relationships),
            'total_relationships': len(all_refs),
            'unique_referenced_files': len(set(all_refs)),
        }
