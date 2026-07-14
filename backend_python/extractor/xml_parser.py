"""
XML parser for DWF manifest and descriptor files.

Extracts structured information from XML documents without full parsing.
"""

import re
from typing import List, Dict, Optional, Tuple


class XMLParser:
    """Lightweight XML parser for DWF files."""

    def __init__(self, xml_content: str):
        """
        Initialize XML parser.
        
        Args:
            xml_content: XML document content as string
        """
        self.content = xml_content

    @staticmethod
    def extract_root_element(xml_content: str) -> Optional[str]:
        """
        Extract root element tag name without parsing.
        
        Args:
            xml_content: XML document content
            
        Returns:
            Root element tag name or None
        """
        # Skip XML declaration and DOCTYPE
        content = xml_content.lstrip()
        
        # Remove XML declaration
        if content.startswith('<?xml'):
            content = content.split('?>', 1)[1]
        
        # Remove DOCTYPE
        if '<!DOCTYPE' in content:
            content = re.sub(r'<!DOCTYPE[^>]*>', '', content)
        
        # Find first element
        match = re.search(r'<(\w+)', content)
        if match:
            return match.group(1)
        
        return None

    @staticmethod
    def extract_attribute(element_tag: str, attr_name: str) -> Optional[str]:
        """
        Extract attribute value from element tag.
        
        Args:
            element_tag: Element tag with attributes
            attr_name: Attribute name to extract
            
        Returns:
            Attribute value or None
        """
        pattern = f'{attr_name}\\s*=\\s*["\']([^"\']*)["\']'
        match = re.search(pattern, element_tag, re.IGNORECASE)
        if match:
            return match.group(1)
        return None

    @staticmethod
    def find_elements(xml_content: str, tag_name: str) -> List[str]:
        """
        Find all elements with given tag name.
        
        Args:
            xml_content: XML document content
            tag_name: Tag name to find
            
        Returns:
            List of element strings (opening tag through closing tag)
        """
        elements = []

        # Match tag boundary so "dwf:Section" does not also match "dwf:Sections".
        # Supports both paired tags and self-closing tags.
        open_tag_pattern = rf'<{re.escape(tag_name)}(?:\s+[^>]*?)?\s*(/?)>'
        matches = list(re.finditer(open_tag_pattern, xml_content, re.IGNORECASE))

        for match in matches:
            start = match.start()

            # Self-closing tag: <tag .../>
            if match.group(1) == '/':
                elements.append(match.group(0))
                continue

            # Paired tag: <tag ...> ... </tag>
            closing_pattern = rf'</{re.escape(tag_name)}\s*>'
            closing_match = re.search(closing_pattern, xml_content[start:], re.IGNORECASE)

            if closing_match:
                end = start + closing_match.end()
                elements.append(xml_content[start:end])

        return elements

    @staticmethod
    def extract_namespaces(xml_content: str) -> Dict[str, str]:
        """
        Extract all namespace declarations.
        
        Args:
            xml_content: XML document content
            
        Returns:
            Dictionary mapping namespace prefix -> URI
        """
        namespaces = {}
        
        # Find default namespace: xmlns="..."
        default_match = re.search(r'xmlns\s*=\s*["\']([^"\']*)["\']', xml_content)
        if default_match:
            namespaces[''] = default_match.group(1)
        
        # Find prefixed namespaces: xmlns:prefix="..."
        prefix_pattern = r'xmlns\s*:\s*(\w+)\s*=\s*["\']([^"\']*)["\']'
        for match in re.finditer(prefix_pattern, xml_content):
            namespaces[match.group(1)] = match.group(2)
        
        return namespaces

    @staticmethod
    def find_element_attributes(element_tag: str) -> Dict[str, str]:
        """
        Extract all attributes from element tag.
        
        Args:
            element_tag: Element tag with attributes
            
        Returns:
            Dictionary of attribute name -> value
        """
        attributes = {}
        
        # Pattern: name="value" or name='value'
        pattern = r'(\w+)\s*=\s*["\']([^"\']*)["\']'
        
        for match in re.finditer(pattern, element_tag):
            attributes[match.group(1)] = match.group(2)
        
        return attributes

    @staticmethod
    def extract_text_content(xml_content: str, tag_name: str) -> str:
        """
        Extract text content from first matching element.
        
        Args:
            xml_content: XML document content
            tag_name: Tag name
            
        Returns:
            Text content or empty string
        """
        pattern = f'<{tag_name}[^>]*>([^<]*)</{tag_name}>'
        match = re.search(pattern, xml_content, re.IGNORECASE)
        if match:
            return match.group(1).strip()
        return ""

    def get_root_namespace(self) -> Optional[Tuple[str, str]]:
        """
        Get root element and its namespace.
        
        Returns:
            Tuple of (element_name, namespace_uri) or None
        """
        # Find root element opening tag
        match = re.search(r'<(\w+[:\w]*)\s*([^>]*?)>', self.content)
        if match:
            element = match.group(1)
            attrs_str = match.group(2)
            
            # Extract namespace from attributes
            namespaces = self.extract_namespaces(attrs_str)
            
            # Handle prefixed element
            if ':' in element:
                prefix = element.split(':')[0]
                namespace = namespaces.get(prefix)
            else:
                namespace = namespaces.get('')
            
            return (element, namespace)
        
        return None

    def extract_all_elements_with_attributes(self, tag_name: str) -> List[Dict]:
        """
        Extract all elements with their attributes.
        
        Args:
            tag_name: Tag name to extract
            
        Returns:
            List of dictionaries with attributes
        """
        elements = []
        
        pattern = f'<{tag_name}[^>]*>'
        for match in re.finditer(pattern, self.content, re.IGNORECASE):
            element_tag = match.group(0)
            attributes = self.find_element_attributes(element_tag)
            elements.append(attributes)
        
        return elements
