"""Heuristic reverse-engineering decoder for W2D binaries."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Dict, Iterator, List, Optional

from .geometry import primitive_from_record
from .models import W2DDocument, W2DRecord
from .opcodes import build_length_hints, detect_candidates
from .w2d_format_parser import parse_w2d_stream, W2DRecord as FormatW2DRecord


class BinaryCursor:
    """Minimal cursor reader for binary reverse engineering."""

    def __init__(self, data: bytes, offset: int = 0):
        self.data = data
        self.offset = offset

    def tell(self) -> int:
        return self.offset

    def seek(self, offset: int) -> None:
        if offset < 0 or offset > len(self.data):
            raise ValueError(f"Cursor offset out of range: {offset}")
        self.offset = offset

    def remaining(self) -> int:
        return len(self.data) - self.offset

    def peek_u8(self) -> int:
        return self.data[self.offset]

    def read_u8(self) -> int:
        value = self.peek_u8()
        self.offset += 1
        return value

    def read_bytes(self, length: int) -> bytes:
        if length < 0 or self.offset + length > len(self.data):
            raise ValueError(f"Read out of range: offset={self.offset}, length={length}")
        value = self.data[self.offset:self.offset + length]
        self.offset += length
        return value


@dataclass
class ByteValue:
    offset: int
    value: int


class ByteStreamIterator:
    """Iterator over byte values with offsets for diagnostics."""

    def __init__(self, data: bytes, start: int = 0, end: Optional[int] = None):
        self.data = data
        self.start = start
        self.end = len(data) if end is None else min(end, len(data))

    def __iter__(self) -> Iterator[ByteValue]:
        for index in range(self.start, self.end):
            yield ByteValue(offset=index, value=self.data[index])


class W2DDecoder:
    """Decode candidate W2D records using comparison-report heuristics."""

    def __init__(self, comparison_report_path: Optional[str] = None, comparison_report: Optional[Dict[str, object]] = None):
        self.comparison_report_path = comparison_report_path
        self.comparison_report = comparison_report or self._load_comparison_report(comparison_report_path)

    def decode_file(self, file_path: str, output_path: Optional[str] = None) -> W2DDocument:
        path = Path(file_path)
        data = path.read_bytes()
        structure = self._match_structure(path)
        common_header = structure.get("common_header", [0, 0]) if structure else [0, 0]
        geometry_region = structure.get("candidate_geometry_region") if structure else None
        trailing_metadata = structure.get("trailing_metadata") if structure else [len(data), len(data)]

        region_start, region_end = self._resolve_geometry_region(data, common_header, geometry_region, trailing_metadata)
        
        # TRY PROPER FORMAT PARSER FIRST
        try:
            format_records = parse_w2d_stream(data, region_start, region_end)
            if format_records and len(format_records) > 0:
                # Convert format parser records to W2DRecord objects
                records = self._convert_format_records(format_records)
                # Success! Use these records
            else:
                # Fallback to heuristic parsing
                length_hints = build_length_hints(self.comparison_report)
                records = self._parse_records(data, region_start, region_end, length_hints)
        except Exception:
            # Fallback to heuristic parsing on any error
            length_hints = build_length_hints(self.comparison_report)
            records = self._parse_records(data, region_start, region_end, length_hints)
        
        geometry_primitives = [primitive_from_record(record) for record in records]

        for record, primitive in zip(records, geometry_primitives):
            record.record_type = primitive.type.value
            record.attributes.update({
                "geometry_attributes": primitive.attributes,
                "coordinate_count": len(primitive.coordinates),
            })

        document = W2DDocument(
            metadata={
                "file": path.name,
                "source_path": str(path),
                "file_size": len(data),
                "comparison_report_path": self.comparison_report_path,
                "common_header_range": common_header,
                "candidate_geometry_region": [region_start, region_end],
                "trailing_metadata_range": trailing_metadata,
                "header_ascii": self._header_ascii(data, common_header),
                "matched_structure": structure,
            },
            records=records,
            geometry_primitives=geometry_primitives,
        )
        if output_path:
            document.to_json_file(output_path)
        return document

    def _convert_format_records(self, format_records: List[FormatW2DRecord]) -> List[W2DRecord]:
        """Convert FormatW2DRecord objects from proper parser to W2DRecord objects."""
        records: List[W2DRecord] = []
        for frec in format_records:
            # Determine record type based on coordinates/text
            record_type = "UNKNOWN"
            if frec.coordinates:
                if len(frec.coordinates) == 1:
                    record_type = "CIRCLE" if frec.attribute_value else "POINT"
                elif len(frec.coordinates) == 2:
                    record_type = "LINE"
                else:
                    record_type = "POLYLINE" if frec.opcode.opcode_byte == 0x02 else "POLYGON"
            elif frec.text_value:
                record_type = "TEXT"
            elif frec.layer_name:
                record_type = "LAYER"
            elif frec.opcode in (frec.opcode.Color, frec.opcode.LineWeight, frec.opcode.LineStyle, frec.opcode.Fill):
                record_type = "ATTRIBUTE"
            
            record = W2DRecord(
                offset=frec.offset,
                opcode=frec.opcode_hex,
                payload_length=frec.payload_length,
                payload_bytes=frec.payload_bytes,
                record_type=record_type,
                attributes={
                    "parse_strategy": "proper_format_parser",
                    "has_error": frec.error is not None,
                },
            )
            if frec.error:
                record.attributes["parse_error"] = frec.error
            records.append(record)
        return records

    def iter_region_bytes(self, file_path: str) -> ByteStreamIterator:
        path = Path(file_path)
        data = path.read_bytes()
        structure = self._match_structure(path)
        common_header = structure.get("common_header", [0, 0]) if structure else [0, 0]
        geometry_region = structure.get("candidate_geometry_region") if structure else None
        trailing_metadata = structure.get("trailing_metadata") if structure else [len(data), len(data)]
        region_start, region_end = self._resolve_geometry_region(data, common_header, geometry_region, trailing_metadata)
        return ByteStreamIterator(data, start=region_start, end=region_end)

    def _parse_records(self, data: bytes, region_start: int, region_end: int, length_hints: List[int]) -> List[W2DRecord]:
        records: List[W2DRecord] = []
        cursor = BinaryCursor(data, region_start)

        while cursor.tell() < region_end:
            record_offset = cursor.tell()
            candidates = detect_candidates(data, record_offset, region_end, length_hints)
            if not candidates:
                remaining = region_end - record_offset
                if remaining <= 0:
                    break
                payload = cursor.read_bytes(remaining)
                records.append(W2DRecord(
                    offset=record_offset,
                    opcode="0x00",
                    payload_length=len(payload),
                    payload_bytes=payload,
                    attributes={"parse_strategy": "trailing_fallback"},
                ))
                break

            candidate = candidates[0]
            opcode = cursor.read_u8()
            header_size = self._header_size(candidate.length_source)
            if header_size:
                cursor.read_bytes(header_size)
            payload = cursor.read_bytes(min(candidate.payload_length, cursor.remaining()))
            records.append(W2DRecord(
                offset=record_offset,
                opcode=f"0x{opcode:02X}",
                payload_length=len(payload),
                payload_bytes=payload,
                attributes={
                    "parse_strategy": candidate.length_source,
                    "candidate_score": candidate.score,
                    "candidate_reasons": candidate.reasons,
                },
            ))

        return records

    def _match_structure(self, path: Path) -> Optional[Dict[str, object]]:
        file_structures = self.comparison_report.get("file_structures", []) if isinstance(self.comparison_report, dict) else []
        normalized = path.as_posix().lower()
        basename = path.name.lower()

        exact: List[Dict[str, object]] = []
        basename_matches: List[Dict[str, object]] = []
        for structure in file_structures:
            file_path = str(structure.get("file_path", "")).replace('\\', '/').lower()
            if normalized.endswith(file_path):
                exact.append(structure)
            if Path(file_path).name.lower() == basename:
                basename_matches.append(structure)
        if exact:
            return exact[0]
        if len(basename_matches) == 1:
            return basename_matches[0]
        return None

    @staticmethod
    def _resolve_geometry_region(data: bytes, common_header: List[int], geometry_region: Optional[List[int]], trailing_metadata: List[int]) -> tuple[int, int]:
        if geometry_region and len(geometry_region) == 2 and geometry_region[1] > geometry_region[0]:
            start = max(0, geometry_region[0])
            end = min(len(data), geometry_region[1])
            return start, end

        header_end = common_header[1] if len(common_header) == 2 else 0
        metadata_start = trailing_metadata[0] if len(trailing_metadata) == 2 else len(data)
        return max(0, header_end), min(len(data), metadata_start)

    @staticmethod
    def _header_ascii(data: bytes, common_header: List[int]) -> str:
        if len(common_header) != 2:
            return ""
        sample = data[common_header[0]:common_header[1] + 256]
        return re.sub(r"\s+", " ", sample.decode("ascii", errors="ignore")).strip()[:240]

    @staticmethod
    def _header_size(source: str) -> int:
        return {
            "u8_prefix": 1,
            "u16_prefix": 2,
            "u32_prefix": 4,
            "hint_payload": 0,
        }.get(source, 0)

    @staticmethod
    def _load_comparison_report(path: Optional[str]) -> Dict[str, object]:
        if not path:
            return {}
        return json.loads(Path(path).read_text(encoding="utf-8"))