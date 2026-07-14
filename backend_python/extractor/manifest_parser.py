"""
DWF manifest parser for extracting sheet and resource information.

Parses manifest.xml files to discover drawing sheets and their associated resources.
"""

from typing import List, Dict, Optional, Tuple
from .xml_parser import XMLParser
from .models import Sheet, Resource, ResourceType


class ManifestParser:
    """Parses DWF manifest.xml files."""

    # MIME type to resource type mapping
    MIME_TYPE_MAPPING = {
        'w2d': ResourceType.W2D,
        'application/x-w2d': ResourceType.W2D,
        'font': ResourceType.FONT,
        'application/x-font': ResourceType.FONT,
        'image': ResourceType.IMAGE,
        'png': ResourceType.IMAGE,
        'jpeg': ResourceType.IMAGE,
        'gif': ResourceType.IMAGE,
        'xml': ResourceType.METADATA,
        'application/xml': ResourceType.METADATA,
        'dsd': ResourceType.METADATA,
        'application/x-dsd': ResourceType.METADATA,
    }

    ROLE_TYPE_MAPPING = {
        'thumbnail': ResourceType.THUMBNAIL,
        'streaming graphics': ResourceType.W2D,
        'vector markup': ResourceType.W2D,
        'font': ResourceType.FONT,
        '2d streaming graphics': ResourceType.W2D,
        'descriptor': ResourceType.METADATA,
        'markup object definition': ResourceType.METADATA,
        'markup private': ResourceType.METADATA,
    }

    def __init__(self, manifest_content: str):
        """
        Initialize manifest parser.
        
        Args:
            manifest_content: Content of manifest.xml
        """
        self.content = manifest_content
        self.parser = XMLParser(manifest_content)

    def parse_sheets(self) -> List[Sheet]:
        """
        Parse all drawing sheets from manifest.
        
        Returns:
            List of Sheet objects
        """
        sheets = []
        
        # Find all Section elements
        section_elements = self.parser.find_elements(self.content, 'dwf:Section')
        
        for section_elem in section_elements:
            try:
                sheet = self._parse_section_element(section_elem)
                if sheet:
                    sheets.append(sheet)
            except Exception as e:
                # Log but continue parsing other sections
                print(f"Error parsing section: {e}")
        
        return sheets

    def _parse_section_element(self, section_elem: str) -> Optional[Sheet]:
        """
        Parse a single section element.
        
        Args:
            section_elem: Section element string
            
        Returns:
            Sheet object or None
        """
        # Extract section attributes
        attrs = self.parser.find_element_attributes(section_elem)
        
        section_type = attrs.get('type', '')
        section_name = attrs.get('name', '')
        section_title = attrs.get('title', '')
        
        # Prefer title over name
        sheet_name = section_title or section_name
        
        sheet = Sheet(
            sheet_name=sheet_name,
            sheet_id=section_name,
            section_type=section_type,
            provider=None,
            source_file=None,
        )
        
        # Extract Source information
        source_elements = self.parser.find_elements(section_elem, 'dwf:Source')
        if source_elements:
            source_attrs = self.parser.find_element_attributes(source_elements[0])
            sheet.provider = source_attrs.get('provider')
            sheet.source_file = source_attrs.get('href')
        
        # Extract Resources
        resources = self._parse_resources(section_elem)
        sheet.resources = resources
        
        # Categorize resources
        for resource in resources:
            if resource.resource_type == ResourceType.W2D:
                sheet.w2d_files.append(resource.filename)
            elif resource.resource_type == ResourceType.FONT:
                sheet.font_files.append(resource.filename)
            elif resource.resource_type in (ResourceType.IMAGE, ResourceType.THUMBNAIL):
                sheet.image_files.append(resource.filename)
            elif resource.resource_type == ResourceType.METADATA:
                sheet.metadata_files.append(resource.filename)
            else:
                sheet.other_files.append(resource.filename)
        
        return sheet

    def _parse_resources(self, section_elem: str) -> List[Resource]:
        """
        Parse all resources within a section.
        
        Args:
            section_elem: Section element string
            
        Returns:
            List of Resource objects
        """
        resources = []
        
        # Find all Resource elements
        resource_elements = self.parser.find_elements(section_elem, 'dwf:Resource')
        
        for resource_elem in resource_elements:
            try:
                resource = self._parse_resource_element(resource_elem)
                if resource:
                    resources.append(resource)
            except Exception as e:
                print(f"Error parsing resource: {e}")
        
        return resources

    def _parse_resource_element(self, resource_elem: str) -> Optional[Resource]:
        """
        Parse a single resource element.
        
        Args:
            resource_elem: Resource element string
            
        Returns:
            Resource object or None
        """
        attrs = self.parser.find_element_attributes(resource_elem)
        
        href = attrs.get('href', '')
        mime_type = attrs.get('mime', '')
        role = attrs.get('role', '')
        
        if not href:
            return None
        
        # Extract filename from href
        filename = href.split('/')[-1] if '/' in href else href
        
        # Classify resource type
        resource_type = self._classify_resource(mime_type, role)
        
        resource = Resource(
            filename=filename,
            resource_type=resource_type,
            mime_type=mime_type,
            role=role,
            href=href,
        )
        
        return resource

    def _classify_resource(self, mime_type: str, role: str) -> ResourceType:
        """
        Classify resource type based on MIME type and role.
        
        Args:
            mime_type: MIME type string
            role: Role description
            
        Returns:
            ResourceType enum value
        """
        # Check role first (more specific)
        role_lower = role.lower() if role else ""
        for role_pattern, res_type in self.ROLE_TYPE_MAPPING.items():
            if role_pattern in role_lower:
                return res_type
        
        # Check MIME type
        mime_lower = mime_type.lower() if mime_type else ""
        for mime_pattern, res_type in self.MIME_TYPE_MAPPING.items():
            if mime_pattern in mime_lower:
                return res_type
        
        return ResourceType.UNKNOWN

    def get_unique_namespaces(self) -> List[str]:
        """
        Get all unique namespaces declared in manifest.
        
        Returns:
            List of namespace URIs
        """
        namespaces = self.parser.extract_namespaces(self.content)
        return list(namespaces.values())

    def get_total_resources(self) -> int:
        """
        Count total resources in manifest.
        
        Returns:
            Total number of resources
        """
        sheets = self.parse_sheets()
        return sum(len(sheet.resources) for sheet in sheets)
