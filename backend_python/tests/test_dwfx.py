"""
Unit tests for DWFx container reader.
"""

import unittest
import tempfile
import zipfile
from pathlib import Path

from dwfx import DWFxReader, DWFDocument, Resource, ResourceType, Sheet


class TestDWFxReader(unittest.TestCase):
    """Test DWFx container discovery."""
    
    def setUp(self):
        """Create a test DWFx archive."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.zip_path = Path(self.temp_dir.name) / "test.dwfx"
        
        # Create test archive
        with zipfile.ZipFile(self.zip_path, 'w') as zf:
            # Add manifest
            zf.writestr('manifest.xml', b'''<?xml version="1.0"?>
<manifest xmlns="http://autodesk.com/dwf/manifest/2.0">
  <dwf:Section type="com.autodesk.dwf.ePlot">
    <dwf:Source file="drawing.xml" type="com.autodesk.dwf"/>
  </dwf:Section>
</manifest>
''')
            
            # Add W2D geometry file
            zf.writestr('content/drawing.w2d', b'W2D binary data')
            
            # Add XML metadata
            zf.writestr('content/descriptor.xml', b'''<?xml version="1.0"?>
<object/>
''')
            
            # Add image
            zf.writestr('content/thumbnail.png', b'PNG data')
            
            # Add font
            zf.writestr('content/arial.ttf', b'TTF data')
            
            # Add relationship file
            zf.writestr('content/_rels/.rels', b'''<?xml version="1.0"?>
<Relationships/>
''')
    
    def tearDown(self):
        """Clean up test files."""
        self.temp_dir.cleanup()
    
    def test_discover_valid_dwfx(self):
        """Test discovering a valid DWFx file."""
        reader = DWFxReader()
        doc = reader.discover(str(self.zip_path))
        
        self.assertIsNotNone(doc)
        self.assertEqual(doc.total_files, 6)
        self.assertGreater(doc.discovery_time_ms, 0)
    
    def test_discover_file_not_found(self):
        """Test error handling for missing file."""
        reader = DWFxReader()
        
        with self.assertRaises(FileNotFoundError):
            reader.discover("/nonexistent/file.dwfx")
    
    def test_discover_invalid_zip(self):
        """Test error handling for invalid ZIP file."""
        bad_zip_path = Path(self.temp_dir.name) / "bad.zip"
        bad_zip_path.write_bytes(b"not a zip file")
        
        reader = DWFxReader()
        
        with self.assertRaises(zipfile.BadZipFile):
            reader.discover(str(bad_zip_path))
    
    def test_resource_classification(self):
        """Test that resources are correctly classified."""
        reader = DWFxReader()
        doc = reader.discover(str(self.zip_path))
        
        # Check resource types
        types_found = {r.resource_type for r in doc.resources}
        
        self.assertIn(ResourceType.MANIFEST, types_found)
        self.assertIn(ResourceType.W2D, types_found)
        self.assertIn(ResourceType.METADATA, types_found)
        self.assertIn(ResourceType.IMAGE, types_found)
        self.assertIn(ResourceType.FONT, types_found)
        self.assertIn(ResourceType.RELATIONSHIP, types_found)
    
    def test_geometry_files_identified(self):
        """Test that W2D geometry files are identified."""
        reader = DWFxReader()
        doc = reader.discover(str(self.zip_path))
        
        self.assertGreater(len(doc.geometry_files), 0)
        self.assertIn('content/drawing.w2d', doc.geometry_files)
    
    def test_xml_files_counted(self):
        """Test that XML files are counted."""
        reader = DWFxReader()
        doc = reader.discover(str(self.zip_path))
        
        self.assertGreater(doc.xml_files_found, 0)
    
    def test_mime_types_assigned(self):
        """Test that MIME types are correctly assigned."""
        reader = DWFxReader()
        doc = reader.discover(str(self.zip_path))
        
        # Find W2D resource
        w2d = next((r for r in doc.resources if r.resource_type == ResourceType.W2D), None)
        self.assertIsNotNone(w2d)
        self.assertEqual(w2d.mime_type, 'application/x-w2d')
        
        # Find image resource
        img = next((r for r in doc.resources if r.resource_type == ResourceType.IMAGE), None)
        self.assertIsNotNone(img)
        self.assertEqual(img.mime_type, 'image/png')
    
    def test_compression_info(self):
        """Test compression information extraction."""
        reader = DWFxReader()
        doc = reader.discover(str(self.zip_path))
        
        for resource in doc.resources:
            self.assertGreater(resource.size_bytes, 0)
            self.assertGreaterEqual(resource.compressed_bytes, 0)
            self.assertIsNotNone(resource.compression_method)
    
    def test_document_properties(self):
        """Test DWFDocument properties."""
        reader = DWFxReader()
        doc = reader.discover(str(self.zip_path))
        
        self.assertGreater(doc.file_size_bytes, 0)
        self.assertEqual(doc.total_resources_count, 6)
        self.assertGreater(doc.total_uncompressed_size, 0)
        self.assertGreater(doc.total_compressed_size, 0)
        self.assertGreater(doc.compression_ratio, 0)
    
    def test_resource_type_counts(self):
        """Test resource type counting."""
        reader = DWFxReader()
        doc = reader.discover(str(self.zip_path))
        
        type_counts = doc.resource_types
        
        self.assertIn('w2d', type_counts)
        self.assertIn('image', type_counts)
        self.assertIn('font', type_counts)
        self.assertGreater(type_counts['w2d'], 0)
    
    def test_json_serialization(self):
        """Test conversion to JSON."""
        reader = DWFxReader()
        doc = reader.discover(str(self.zip_path))
        
        # Convert to dict
        data = doc.to_dict()
        self.assertIn('file', data)
        self.assertIn('resources', data)
        self.assertIn('geometry', data)
        self.assertIn('discovery', data)
        
        # Convert to JSON string
        json_str = doc.to_json()
        self.assertIn('w2d', json_str)
        self.assertIn('w2d_count', json_str)
    
    def test_json_file_output(self):
        """Test saving to JSON file."""
        reader = DWFxReader()
        doc = reader.discover(str(self.zip_path))
        
        output_path = Path(self.temp_dir.name) / "output.json"
        doc.to_json_file(str(output_path))
        
        self.assertTrue(output_path.exists())
        
        # Verify content
        import json
        with open(output_path) as f:
            data = json.load(f)
        
        self.assertIn('file', data)
        self.assertIn('resources', data)


class TestResourceModel(unittest.TestCase):
    """Test Resource data model."""
    
    def test_resource_to_dict(self):
        """Test Resource serialization."""
        resource = Resource(
            filename="test.w2d",
            resource_type=ResourceType.W2D,
            mime_type="application/x-w2d",
            size_bytes=1000,
            compressed_bytes=500,
            compression_method="deflated",
        )
        
        data = resource.to_dict()
        
        self.assertEqual(data['filename'], 'test.w2d')
        self.assertEqual(data['type'], 'w2d')
        self.assertEqual(data['mime_type'], 'application/x-w2d')
        self.assertEqual(data['size_bytes'], 1000)
        self.assertEqual(data['compression_ratio'], 0.5)


class TestSheetModel(unittest.TestCase):
    """Test Sheet data model."""
    
    def test_sheet_resource_categorization(self):
        """Test that sheets categorize resources correctly."""
        sheet = Sheet(
            name="Drawing 1",
            sheet_id="sheet1",
            section_type="com.autodesk.dwf.ePlot",
        )
        
        # Add resources
        sheet.resources.append(Resource(
            filename="geometry.w2d",
            resource_type=ResourceType.W2D,
            mime_type="application/x-w2d",
            size_bytes=1000,
            compressed_bytes=500,
            compression_method="deflated",
        ))
        
        sheet.resources.append(Resource(
            filename="arial.ttf",
            resource_type=ResourceType.FONT,
            mime_type="font/ttf",
            size_bytes=200000,
            compressed_bytes=100000,
            compression_method="deflated",
        ))
        
        sheet.resources.append(Resource(
            filename="thumbnail.png",
            resource_type=ResourceType.IMAGE,
            mime_type="image/png",
            size_bytes=50000,
            compressed_bytes=40000,
            compression_method="deflated",
        ))
        
        # Verify categorization
        self.assertEqual(len(sheet.w2d_files), 1)
        self.assertEqual(len(sheet.font_files), 1)
        self.assertEqual(len(sheet.image_files), 1)
        self.assertEqual(sheet.total_resources, 3)
        
        # Verify names
        self.assertIn("geometry.w2d", sheet.w2d_files)
        self.assertIn("arial.ttf", sheet.font_files)
        self.assertIn("thumbnail.png", sheet.image_files)
    
    def test_sheet_to_dict(self):
        """Test Sheet serialization."""
        sheet = Sheet(
            name="Drawing",
            sheet_id="id1",
            section_type="type",
        )
        
        data = sheet.to_dict()
        
        self.assertEqual(data['name'], 'Drawing')
        self.assertEqual(data['id'], 'id1')
        self.assertEqual(data['type'], 'type')
        self.assertEqual(data['total_resources'], 0)


class TestDWFxFileDetection(unittest.TestCase):
    """Test DWFx file format detection."""
    
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
    
    def tearDown(self):
        self.temp_dir.cleanup()
    
    def test_is_dwfx_valid(self):
        """Test detection of valid DWFx file."""
        zip_path = Path(self.temp_dir.name) / "test.dwfx"
        with zipfile.ZipFile(zip_path, 'w') as zf:
            zf.writestr('test.txt', b'data')
        
        self.assertTrue(DWFxReader.is_dwfx(str(zip_path)))
    
    def test_is_dwfx_invalid(self):
        """Test detection of invalid file."""
        txt_path = Path(self.temp_dir.name) / "test.txt"
        txt_path.write_bytes(b"not a zip")
        
        self.assertFalse(DWFxReader.is_dwfx(str(txt_path)))
    
    def test_is_dwfx_missing_file(self):
        """Test detection with missing file."""
        self.assertFalse(DWFxReader.is_dwfx("/nonexistent/file.dwfx"))


if __name__ == '__main__':
    unittest.main()
