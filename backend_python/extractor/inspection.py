"""Comprehensive DWF/DWFx inspection without geometry decoding."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
import zipfile

from .relationship_parser import RelationshipParser
from .xml_parser import XMLParser
from .zip_reader import ZipReader


@dataclass
class DWFInspectionReport:
    file_path: str
    container_type: str
    dwf_version: Optional[str]
    dwfx_version: Optional[str]
    zip_offset: Optional[int]
    file_size_bytes: int
    compression_methods: Dict[str, int] = field(default_factory=dict)
    internal_files: List[Dict[str, Any]] = field(default_factory=list)
    xml_manifests: List[Dict[str, Any]] = field(default_factory=list)
    relationship_files: List[str] = field(default_factory=list)
    relationships: Dict[str, Any] = field(default_factory=dict)
    namespaces: List[str] = field(default_factory=list)
    embedded_resources: List[Dict[str, Any]] = field(default_factory=list)
    w2d_resources: List[Dict[str, Any]] = field(default_factory=list)
    preview_images: List[Dict[str, Any]] = field(default_factory=list)
    fonts: List[Dict[str, Any]] = field(default_factory=list)
    metadata: List[Dict[str, Any]] = field(default_factory=list)
    digital_signatures: List[Dict[str, Any]] = field(default_factory=list)
    custom_properties: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_path": self.file_path,
            "container_type": self.container_type,
            "dwf_version": self.dwf_version,
            "dwfx_version": self.dwfx_version,
            "zip_offset": self.zip_offset,
            "file_size_bytes": self.file_size_bytes,
            "compression_methods": self.compression_methods,
            "internal_files": self.internal_files,
            "xml_manifests": self.xml_manifests,
            "relationship_files": self.relationship_files,
            "relationships": self.relationships,
            "namespaces": self.namespaces,
            "embedded_resources": self.embedded_resources,
            "w2d_resources": self.w2d_resources,
            "preview_images": self.preview_images,
            "fonts": self.fonts,
            "metadata": self.metadata,
            "digital_signatures": self.digital_signatures,
            "custom_properties": self.custom_properties,
            "warnings": self.warnings,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_json_file(self, output_path: str) -> None:
        Path(output_path).write_text(self.to_json(), encoding="utf-8")

    def to_text(self) -> str:
        lines = [
            "DWF Inspection Report",
            "====================",
            f"File: {self.file_path}",
            f"Container Type: {self.container_type}",
            f"DWF Version: {self.dwf_version or 'unknown'}",
            f"DWFx Version: {self.dwfx_version or 'unknown'}",
            f"ZIP Offset: {self.zip_offset if self.zip_offset is not None else 'n/a'}",
            f"File Size: {self.file_size_bytes} bytes",
            "",
            "Compression Methods:",
        ]
        for method, count in sorted(self.compression_methods.items()):
            lines.append(f"- {method}: {count}")
        lines.extend([
            "",
            f"Internal Files: {len(self.internal_files)}",
            f"XML Manifests: {len(self.xml_manifests)}",
            f"Relationship Files: {len(self.relationship_files)}",
            f"Namespaces: {len(self.namespaces)}",
            f"Embedded Resources: {len(self.embedded_resources)}",
            f"W2D Resources: {len(self.w2d_resources)}",
            f"Preview Images: {len(self.preview_images)}",
            f"Fonts: {len(self.fonts)}",
            f"Metadata Files: {len(self.metadata)}",
            f"Digital Signatures: {len(self.digital_signatures)}",
            f"Custom Properties: {len(self.custom_properties)}",
            "",
            "W2D Details:",
        ])
        for resource in self.w2d_resources:
            lines.append(
                f"- {resource['path']} | size={resource['file_size']} | magic={resource['magic_number']} | "
                f"version={resource['version'] or 'unknown'} | entropy={resource['entropy']:.4f}"
            )
        if self.warnings:
            lines.extend(["", "Warnings:"])
            for warning in self.warnings:
                lines.append(f"- {warning}")
        return "\n".join(lines)

    def to_text_file(self, output_path: str) -> None:
        Path(output_path).write_text(self.to_text(), encoding="utf-8")


class DWFInspector:
    """Inspect DWF and DWFx files without geometry decoding."""

    SIGNATURE_PATTERNS = [
        re.compile(r"_xmlsignatures", re.IGNORECASE),
        re.compile(r"\.p7s$", re.IGNORECASE),
        re.compile(r"\.sig$", re.IGNORECASE),
        re.compile(r"signature", re.IGNORECASE),
        re.compile(r"origin\.sigs", re.IGNORECASE),
    ]

    def inspect(self, file_path: str) -> DWFInspectionReport:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        raw_prefix = path.read_bytes()[:512]
        dwf_version = self._detect_dwf_version(raw_prefix)
        zip_offset = raw_prefix.find(b"PK\x03\x04")
        is_zip = zipfile.is_zipfile(path)
        container_type = "DWFx" if is_zip else "DWF"

        report = DWFInspectionReport(
            file_path=str(path),
            container_type=container_type,
            dwf_version=dwf_version,
            dwfx_version=None,
            zip_offset=zip_offset if zip_offset >= 0 else None,
            file_size_bytes=path.stat().st_size,
        )

        if not is_zip:
            report.warnings.append("Binary DWF inspection is limited because no ZIP container was detected")
            return report

        with ZipReader(str(path)) as zip_reader:
            xml_files = zip_reader.extract_xml_files()
            report.internal_files = self._inspect_internal_files(zip_reader)
            report.compression_methods = self._collect_compression_methods(report.internal_files)
            report.xml_manifests = self._inspect_xml_files(xml_files)
            report.dwfx_version = self._detect_dwfx_version(xml_files)
            report.relationship_files = [name for name in zip_reader.get_file_list() if name.lower().endswith('.rels')]
            report.relationships = self._inspect_relationships(xml_files)
            report.namespaces = self._collect_namespaces(xml_files)
            report.embedded_resources = self._collect_embedded_resources(xml_files)
            report.preview_images = [item for item in report.embedded_resources if item.get('resource_kind') == 'preview_image']
            report.fonts = [item for item in report.embedded_resources if item.get('resource_kind') == 'font']
            report.metadata = self._collect_metadata(report.internal_files, report.embedded_resources)
            report.custom_properties = self._collect_custom_properties(xml_files)
            report.digital_signatures = self._collect_digital_signatures(zip_reader.get_file_list(), xml_files)
            report.w2d_resources = self._inspect_w2d_resources(zip_reader, report.internal_files, report.embedded_resources)

        return report

    def _inspect_internal_files(self, zip_reader: ZipReader) -> List[Dict[str, Any]]:
        files: List[Dict[str, Any]] = []
        for filename in zip_reader.get_file_list():
            info = zip_reader.get_file_info(filename)
            files.append({
                "path": filename.replace('\\', '/'),
                "file_size": info['size_uncompressed'],
                "compressed_size": info['size_compressed'],
                "compression_method": self._compression_name(info['compression_type']),
                "crc32": f"0x{info['crc']:08x}",
                "created_date": info['created_date'],
                "category": self._categorize_path(filename),
            })
        return files

    def _inspect_xml_files(self, xml_files: Dict[str, str]) -> List[Dict[str, Any]]:
        inspected: List[Dict[str, Any]] = []
        for filename, content in xml_files.items():
            parser = XMLParser(content)
            root = parser.get_root_namespace()
            attrs = {}
            root_tag_match = re.search(r"<[^!?][^>]*>", content)
            if root_tag_match:
                attrs = XMLParser.find_element_attributes(root_tag_match.group(0))
            inspected.append({
                "path": filename.replace('\\', '/'),
                "root_element": root[0] if root else None,
                "root_namespace": root[1] if root else None,
                "version": attrs.get('version'),
                "namespaces": XMLParser.extract_namespaces(content),
            })
        return inspected

    def _detect_dwfx_version(self, xml_files: Dict[str, str]) -> Optional[str]:
        manifest = xml_files.get('manifest.xml')
        if not manifest:
            return None
        match = re.search(r"<[^>]*Manifest[^>]*\bversion=[\"']([^\"']+)[\"']", manifest, re.IGNORECASE)
        if match:
            return match.group(1)
        return None

    def _inspect_relationships(self, xml_files: Dict[str, str]) -> Dict[str, Any]:
        parser = RelationshipParser(xml_files)
        return {
            "graph": parser.build_relationship_graph(),
            "stats": parser.get_relationship_stats(),
        }

    def _collect_namespaces(self, xml_files: Dict[str, str]) -> List[str]:
        namespaces = set()
        for content in xml_files.values():
            namespaces.update(XMLParser.extract_namespaces(content).values())
        return sorted(namespaces)

    def _collect_embedded_resources(self, xml_files: Dict[str, str]) -> List[Dict[str, Any]]:
        resources: List[Dict[str, Any]] = []
        pattern = re.compile(r"<[^>]*(?:GraphicResource|ImageResource|FontResource|Resource)\b[^>]*>", re.IGNORECASE)
        for filename, content in xml_files.items():
            for tag in pattern.findall(content):
                attrs = XMLParser.find_element_attributes(tag)
                href = attrs.get('href')
                if not href:
                    continue
                mime = attrs.get('mime', '')
                role = attrs.get('role', '')
                resource = {
                    "source_xml": filename.replace('\\', '/'),
                    "path": href.replace('\\', '/'),
                    "mime": mime,
                    "role": role,
                    "object_id": attrs.get('objectId'),
                    "parent_object_id": attrs.get('parentObjectId'),
                    "internal_id": attrs.get('internalId'),
                    "size": self._safe_int(attrs.get('size')),
                    "transform": self._parse_transform(attrs.get('transform')),
                    "resource_kind": self._resource_kind(mime, role, href),
                }
                resources.append(resource)
        return resources

    def _collect_metadata(self, internal_files: List[Dict[str, Any]], resources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        metadata: List[Dict[str, Any]] = []
        for item in internal_files:
            if item['category'] in {'xml', 'metadata', 'manifest'}:
                metadata.append(item)
        for resource in resources:
            if resource['resource_kind'] == 'metadata':
                metadata.append(resource)
        return metadata

    def _collect_custom_properties(self, xml_files: Dict[str, str]) -> List[Dict[str, Any]]:
        properties: List[Dict[str, Any]] = []
        pattern = re.compile(r"<[^>]*Property\b[^>]*>", re.IGNORECASE)
        for filename, content in xml_files.items():
            for tag in pattern.findall(content):
                attrs = XMLParser.find_element_attributes(tag)
                if 'name' not in attrs:
                    continue
                properties.append({
                    "source_xml": filename.replace('\\', '/'),
                    "name": attrs.get('name'),
                    "value": attrs.get('value'),
                    "category": attrs.get('category'),
                    "type": attrs.get('type'),
                })
        return properties

    def _collect_digital_signatures(self, file_list: List[str], xml_files: Dict[str, str]) -> List[Dict[str, Any]]:
        signatures: List[Dict[str, Any]] = []
        for path in file_list:
            if any(pattern.search(path) for pattern in self.SIGNATURE_PATTERNS):
                signatures.append({"path": path.replace('\\', '/'), "source": "archive_path"})
        for filename, content in xml_files.items():
            namespaces = XMLParser.extract_namespaces(content)
            if any('xmldsig' in value.lower() or 'xml-signature' in value.lower() for value in namespaces.values()):
                signatures.append({"path": filename.replace('\\', '/'), "source": "xml_namespace"})
        return signatures

    def _inspect_w2d_resources(self, zip_reader: ZipReader, internal_files: List[Dict[str, Any]], embedded_resources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        size_lookup = {item['path']: item for item in internal_files}
        resource_lookup = {item['path']: item for item in embedded_resources if item.get('resource_kind') == 'w2d'}
        w2d_paths = sorted({item['path'] for item in internal_files if item['path'].lower().endswith('.w2d')})
        inspected: List[Dict[str, Any]] = []
        for path in w2d_paths:
            data = zip_reader.read_file(path.replace('/', '\\') if path not in zip_reader.get_file_list() else path)
            entry = size_lookup.get(path, {})
            resource = resource_lookup.get(path, {})
            header_bytes = data[:16]
            first_256 = data[:256]
            magic_number, version = self._parse_w2d_header(first_256)
            unknown_bytes = [byte for byte in first_256 if byte < 32 and byte not in (9, 10, 13)]
            inspected.append({
                "path": path,
                "file_size": len(data),
                "archive_compression_method": entry.get('compression_method'),
                "header_bytes": header_bytes.hex(),
                "magic_number": magic_number,
                "version": version,
                "compression": self._detect_payload_compression(first_256),
                "unknown_bytes": {
                    "count_in_first_256": len(unknown_bytes),
                    "hex_sample": bytes(unknown_bytes[:64]).hex(),
                },
                "first_256_bytes_hex": first_256.hex(),
                "entropy": self._entropy(data),
                "object_id": resource.get('object_id'),
                "transform": resource.get('transform'),
                "role": resource.get('role'),
                "mime": resource.get('mime'),
            })
        return inspected

    @staticmethod
    def _detect_dwf_version(prefix: bytes) -> Optional[str]:
        match = re.search(rb"\(DWF V([^\)]+)\)", prefix)
        if match:
            return match.group(1).decode('ascii', errors='ignore')
        return None

    @staticmethod
    def _parse_w2d_header(prefix: bytes) -> tuple[str, Optional[str]]:
        magic = None
        version = None
        match = re.search(rb"\((W2D) V([^\)]+)\)", prefix)
        if match:
            magic = match.group(1).decode('ascii', errors='ignore')
            version = match.group(2).decode('ascii', errors='ignore')
        if magic is None:
            magic = prefix[:4].hex()
        return magic, version

    @staticmethod
    def _detect_payload_compression(prefix: bytes) -> str:
        if prefix.startswith(b"\x78\x01") or prefix.startswith(b"\x78\x9c") or prefix.startswith(b"\x78\xda"):
            return "zlib"
        if prefix.startswith(b"\x1f\x8b"):
            return "gzip"
        if prefix.startswith(b"BZh"):
            return "bzip2"
        return "none-detected"

    @staticmethod
    def _entropy(data: bytes) -> float:
        if not data:
            return 0.0
        counts = [0] * 256
        for byte in data:
            counts[byte] += 1
        entropy = 0.0
        length = len(data)
        for count in counts:
            if count == 0:
                continue
            probability = count / length
            entropy -= probability * math.log2(probability)
        return entropy

    @staticmethod
    def _compression_name(method: int) -> str:
        return {
            0: 'stored',
            8: 'deflate',
            12: 'bzip2',
            14: 'lzma',
        }.get(method, f'unknown({method})')

    @staticmethod
    def _categorize_path(path: str) -> str:
        lower = path.lower()
        if lower == 'manifest.xml':
            return 'manifest'
        if lower.endswith('.w2d'):
            return 'w2d'
        if lower.endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff')):
            return 'preview_image'
        if lower.endswith(('.ef_', '.ttf', '.otf', '.fon')):
            return 'font'
        if lower.endswith('.rels'):
            return 'relationship'
        if lower.endswith(('.xml', '.typeinfo', '.dsd')):
            return 'metadata'
        return 'other'

    @staticmethod
    def _collect_compression_methods(internal_files: List[Dict[str, Any]]) -> Dict[str, int]:
        methods: Dict[str, int] = {}
        for item in internal_files:
            method = item['compression_method']
            methods[method] = methods.get(method, 0) + 1
        return methods

    @staticmethod
    def _resource_kind(mime: str, role: str, href: str) -> str:
        mime_lower = mime.lower()
        role_lower = role.lower()
        href_lower = href.lower()
        if href_lower.endswith('.w2d') or 'x-w2d' in mime_lower:
            return 'w2d'
        if any(ext in href_lower for ext in ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff')) or 'thumbnail' in role_lower:
            return 'preview_image'
        if any(ext in href_lower for ext in ('.ef_', '.ttf', '.otf', '.fon')) or 'font' in role_lower:
            return 'font'
        if href_lower.endswith(('.xml', '.dsd', '.typeinfo')) or 'xml' in mime_lower or 'descriptor' in role_lower or 'markup' in role_lower:
            return 'metadata'
        return 'other'

    @staticmethod
    def _safe_int(value: Optional[str]) -> Optional[int]:
        if value is None:
            return None
        try:
            return int(value)
        except ValueError:
            return None

    @staticmethod
    def _parse_transform(value: Optional[str]) -> Optional[List[float]]:
        if not value:
            return None
        numbers: List[float] = []
        for part in value.split():
            try:
                numbers.append(float(part))
            except ValueError:
                return None
        return numbers or None
