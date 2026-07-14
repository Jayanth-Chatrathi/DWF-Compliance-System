"""Unit tests for comprehensive DWF inspection."""

import tempfile
import unittest
import zipfile
from pathlib import Path

from extractor.inspection import DWFInspector


class TestDWFInspector(unittest.TestCase):
    def test_inspect_dwfx_report_contents(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path = Path(temp_dir) / "sample.dwfx"
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("manifest.xml", """<?xml version='1.0'?><dwf:Manifest xmlns:dwf='DWF-Manifest:6.0' version='6.0'><dwf:Section type='com.autodesk.dwf.ePlot' name='sheet1' title='Sheet 1'></dwf:Section></dwf:Manifest>""")
                archive.writestr("_rels/.rels", """<?xml version='1.0'?><Relationships xmlns='http://schemas.openxmlformats.org/package/2006/relationships'></Relationships>""")
                archive.writestr("sheet/descriptor.xml", """<ePlot:Page xmlns:ePlot='DWF-ePlot:1.2' name='Sheet 1'><ePlot:Paper units='mm' width='100' height='50'/><ePlot:Resources><ePlot:GraphicResource role='2d streaming graphics' mime='application/x-w2d' href='sheet/test.w2d' objectId='obj-res-1' transform='1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1'/><ePlot:FontResource role='font' mime='application/x-font' href='sheet/test.ef_' objectId='font-1'/><ePlot:ImageResource role='thumbnail' mime='image/png' href='sheet/thumb.png' objectId='img-1'/><ePlot:Property name='Author' value='Navya' category='Meta' type='string'/></ePlot:Resources></ePlot:Page>""")
                archive.writestr("sheet/test.w2d", b"(W2D V06.01)(Units 'mm')ExampleData")
                archive.writestr("sheet/thumb.png", b"\x89PNG\r\n\x1a\n")
                archive.writestr("sheet/test.ef_", b"font-bytes")
                archive.writestr("_xmlsignatures/sig1.xml", "<Signature xmlns='http://www.w3.org/2000/09/xmldsig#'></Signature>")

            mutated = b"(DWF V06.20)" + archive_path.read_bytes()
            archive_path.write_bytes(mutated)

            report = DWFInspector().inspect(str(archive_path))
            data = report.to_dict()

            self.assertEqual(data['container_type'], 'DWFx')
            self.assertEqual(data['dwf_version'], '06.20')
            self.assertEqual(data['dwfx_version'], '6.0')
            self.assertIn('deflate', data['compression_methods'])
            self.assertEqual(len(data['relationship_files']), 1)
            self.assertIn('DWF-Manifest:6.0', data['namespaces'])
            self.assertEqual(len(data['w2d_resources']), 1)
            self.assertEqual(data['w2d_resources'][0]['magic_number'], 'W2D')
            self.assertEqual(data['w2d_resources'][0]['version'], '06.01')
            self.assertEqual(data['preview_images'][0]['resource_kind'], 'preview_image')
            self.assertEqual(data['fonts'][0]['resource_kind'], 'font')
            self.assertEqual(data['custom_properties'][0]['name'], 'Author')
            self.assertGreaterEqual(len(data['digital_signatures']), 1)

    def test_human_readable_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path = Path(temp_dir) / "sample.dwfx"
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("manifest.xml", "<dwf:Manifest xmlns:dwf='DWF-Manifest:6.0' version='6.0'/>")
            archive_path.write_bytes(b"(DWF V01.00)" + archive_path.read_bytes())
            report = DWFInspector().inspect(str(archive_path))
            text = report.to_text()
            self.assertIn('DWF Inspection Report', text)
            self.assertIn('Container Type: DWFx', text)
            self.assertIn('DWF Version: 01.00', text)


if __name__ == '__main__':
    unittest.main()
