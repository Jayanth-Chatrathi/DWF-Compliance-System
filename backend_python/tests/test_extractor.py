"""
Unit tests for DWF extraction pipeline.

Tests for ZIP reader, XML parser, manifest parser, and main extractor.
"""

import unittest
import tempfile
import json
from pathlib import Path
from extractor import DWFExtractor, ResourceType
from extractor.xml_parser import XMLParser
from extractor.zip_reader import ZipReader
from extractor.manifest_parser import ManifestParser


class TestXMLParser(unittest.TestCase):
    """Tests for XMLParser."""

    def test_extract_root_element(self):
        """Test extracting root element from XML."""
        xml = '<?xml version="1.0"?><dwf:Manifest>content</dwf:Manifest>'
        root = XMLParser.extract_root_element(xml)
        self.assertEqual(root, 'dwf')

    def test_extract_attribute(self):
        """Test extracting attributes."""
        tag = '<dwf:Section type="com.autodesk.dwf" title="Test Sheet">'
        type_val = XMLParser.extract_attribute(tag, 'type')
        title = XMLParser.extract_attribute(tag, 'title')
        
        self.assertEqual(type_val, 'com.autodesk.dwf')
        self.assertEqual(title, 'Test Sheet')

    def test_find_elements(self):
        """Test finding elements."""
        xml = '''<root>
            <item>first</item>
            <item>second</item>
        </root>'''
        items = XMLParser.find_elements(xml, 'item')
        self.assertEqual(len(items), 2)

    def test_extract_namespaces(self):
        """Test extracting namespaces."""
        xml = '''<dwf:Manifest 
            xmlns:dwf="DWF-Manifest:6.0"
            xmlns:ePlot="http://www.autodesk.com"
        >'''
        namespaces = XMLParser.extract_namespaces(xml)
        
        self.assertIn('dwf', namespaces)
        self.assertIn('ePlot', namespaces)
        self.assertEqual(namespaces['dwf'], 'DWF-Manifest:6.0')

    def test_find_element_attributes(self):
        """Test finding all attributes."""
        tag = '<dwf:Resource mime="application/x-w2d" role="graphics" href="file.w2d"/>'
        attrs = XMLParser.find_element_attributes(tag)
        
        self.assertEqual(attrs['mime'], 'application/x-w2d')
        self.assertEqual(attrs['role'], 'graphics')
        self.assertEqual(attrs['href'], 'file.w2d')


class TestManifestParser(unittest.TestCase):
    """Tests for ManifestParser."""

    def setUp(self):
        """Set up test manifest content."""
        self.manifest_content = '''<?xml version="1.0"?>
<dwf:Manifest xmlns:dwf="DWF-Manifest:6.0" version="6.0">
    <dwf:Sections>
        <dwf:Section type="com.autodesk.dwf.ePlot" name="3D" title="3D View">
            <dwf:Source provider="AutoCAD" href="test.dwg"/>
            <dwf:Toc>
                <dwf:Resource mime="application/x-w2d" role="streaming graphics" href="test.w2d"/>
                <dwf:Resource mime="application/x-font" role="font" href="font.ef_"/>
                <dwf:Resource mime="image/png" role="thumbnail" href="thumb.png"/>
            </dwf:Toc>
        </dwf:Section>
    </dwf:Sections>
</dwf:Manifest>'''

    def test_parse_sheets(self):
        """Test parsing sheets."""
        parser = ManifestParser(self.manifest_content)
        sheets = parser.parse_sheets()
        
        self.assertEqual(len(sheets), 1)
        sheet = sheets[0]
        self.assertEqual(sheet.sheet_name, '3D View')
        self.assertEqual(sheet.provider, 'AutoCAD')

    def test_parse_resources(self):
        """Test parsing resources."""
        parser = ManifestParser(self.manifest_content)
        sheets = parser.parse_sheets()
        
        self.assertEqual(len(sheets[0].resources), 3)
        
        # Check resource types
        types = [r.resource_type for r in sheets[0].resources]
        self.assertIn(ResourceType.W2D, types)
        self.assertIn(ResourceType.FONT, types)
        self.assertIn(ResourceType.THUMBNAIL, types)

    def test_resource_categorization(self):
        """Test resource categorization."""
        parser = ManifestParser(self.manifest_content)
        sheets = parser.parse_sheets()
        sheet = sheets[0]
        
        self.assertEqual(len(sheet.w2d_files), 1)
        self.assertEqual(len(sheet.font_files), 1)
        self.assertEqual(len(sheet.image_files), 1)


class TestDWFExtractor(unittest.TestCase):
    """Tests for DWFExtractor."""

    def test_format_detection_dwfx(self):
        """Test detection of DWFx format."""
        # This would require a real DWFx file or mocking
        # For now, test the format detection logic
        pass

    def test_extractor_initialization(self):
        """Test extractor initialization."""
        extractor = DWFExtractor()
        self.assertIsNotNone(extractor.logger)
        self.assertIsNotNone(extractor.ext_logger)

    def test_result_structure(self):
        """Test extraction result structure."""
        # This test would use a real DWFx file
        # Example structure validation
        pass


class TestXMLParserEdgeCases(unittest.TestCase):
    """Edge case tests for XML parser."""

    def test_xml_with_namespaces(self):
        """Test parsing XML with various namespaces."""
        xml = '''<?xml version="1.0"?>
        <root xmlns="default" xmlns:dwf="http://dwf" xmlns:ePlot="http://eplot">
            <dwf:element>content</dwf:element>
        </root>'''
        
        namespaces = XMLParser.extract_namespaces(xml)
        self.assertIn('', namespaces)
        self.assertIn('dwf', namespaces)
        self.assertIn('ePlot', namespaces)

    def test_extract_attribute_with_single_quotes(self):
        """Test attribute extraction with single quotes."""
        tag = "<element attr='value'>"
        value = XMLParser.extract_attribute(tag, 'attr')
        self.assertEqual(value, 'value')

    def test_empty_elements(self):
        """Test handling of empty elements."""
        xml = '<root><empty/><element>text</element></root>'
        elements = XMLParser.find_elements(xml, 'element')
        self.assertEqual(len(elements), 1)


class TestResourceTypeClassification(unittest.TestCase):
    """Tests for resource type classification."""

    def test_classify_w2d(self):
        """Test W2D resource classification."""
        parser = ManifestParser("")
        res_type = parser._classify_resource('application/x-w2d', 'streaming graphics')
        self.assertEqual(res_type, ResourceType.W2D)

    def test_classify_font(self):
        """Test font resource classification."""
        parser = ManifestParser("")
        res_type = parser._classify_resource('application/x-font', 'font')
        self.assertEqual(res_type, ResourceType.FONT)

    def test_classify_image(self):
        """Test image resource classification."""
        parser = ManifestParser("")
        res_type = parser._classify_resource('image/png', 'thumbnail')
        self.assertEqual(res_type, ResourceType.THUMBNAIL)

    def test_classify_unknown(self):
        """Test unknown resource classification."""
        parser = ManifestParser("")
        res_type = parser._classify_resource('application/unknown', 'unknown')
        self.assertEqual(res_type, ResourceType.UNKNOWN)


if __name__ == '__main__':
    unittest.main()
