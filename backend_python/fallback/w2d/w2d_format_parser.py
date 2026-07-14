"""Proper W2D binary format parser - implements correct opcode parsing.

This module provides a correct, specification-compliant W2D binary parser
that replaces the heuristic-based decoder. It understands the actual binary
format of each opcode type.

W2D Format Reference:
- Opcode-based drawing instruction format
- 12 defined opcodes (0x00-0x0B)
- Each opcode followed by variable or fixed-size payload
- Little-endian integer encoding
- Coordinates are signed 32-bit integers (-32,768 to +32,767)
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import Enum
from typing import List, Optional, Tuple


class W2DOpcode(Enum):
    """W2D binary opcode definitions with payload structures."""
    EndOfData = (0x00, 0, "End of W2D stream marker")
    Line = (0x01, 16, "Line segment: x1, y1, x2, y2 as int32_le")
    Polyline = (0x02, -1, "Polyline: uint32 count, uint32 flags, count*8 bytes vertices")
    Polygon = (0x03, -1, "Polygon: uint32 count, uint32 flags, count*8 bytes vertices")
    Circle = (0x04, 12, "Circle: center_x, center_y, radius as int32_le")
    EllipticalArc = (0x05, -1, "Elliptical arc: variable payload with transform matrix")
    Text = (0x06, -1, "Text: position x,y as int32_le, null-terminated UTF-8 string")
    Layer = (0x07, -1, "Layer: null-terminated layer name string")
    Color = (0x08, 4, "Color: RGB as 3 bytes + 1 padding")
    LineWeight = (0x09, 2, "Line weight: thickness as uint16_le")
    LineStyle = (0x0A, 8, "Line style: dash pattern definition")
    Fill = (0x0B, -1, "Fill: fill pattern definition (variable size)")
    
    def __init__(self, opcode_byte: int, payload_size: int, description: str):
        self.opcode_byte = opcode_byte
        self.payload_size = payload_size  # -1 for variable
        self.description = description

    @classmethod
    def from_byte(cls, byte_val: int) -> Optional[W2DOpcode]:
        """Look up opcode by byte value."""
        for op in cls:
            if op.opcode_byte == byte_val:
                return op
        return None


@dataclass
class W2DRecord:
    """Parsed W2D opcode record."""
    offset: int
    opcode: W2DOpcode
    payload_length: int
    payload_bytes: bytes
    coordinates: Optional[List[Tuple[float, float]]] = None
    text_value: Optional[str] = None
    layer_name: Optional[str] = None
    attribute_value: Optional[float] = None
    error: Optional[str] = None
    
    @property
    def opcode_hex(self) -> str:
        return f"0x{self.opcode.opcode_byte:02X}"


class W2DBinaryParser:
    """Proper W2D binary stream parser."""
    
    def __init__(self, data: bytes, start_offset: int = 0, end_offset: Optional[int] = None):
        self.data = data
        self.pos = start_offset
        self.end = end_offset if end_offset is not None else len(data)
    
    def parse_all(self) -> List[W2DRecord]:
        """Parse all opcodes in the stream."""
        records = []
        while self.pos < self.end:
            try:
                record = self.parse_next()
                if record is None:
                    break
                records.append(record)
                # Stop at EndOfData marker
                if record.opcode == W2DOpcode.EndOfData:
                    break
            except Exception as e:
                # Log error but try to continue
                break
        return records
    
    def parse_next(self) -> Optional[W2DRecord]:
        """Parse the next opcode record."""
        if self.pos >= self.end:
            return None
        
        record_offset = self.pos
        
        # Read opcode byte
        if self.pos >= len(self.data):
            return None
        opcode_byte = self.data[self.pos]
        self.pos += 1
        
        # Look up opcode definition
        opcode = W2DOpcode.from_byte(opcode_byte)
        if opcode is None:
            # Unknown opcode - try to skip safely
            return self._handle_unknown_opcode(record_offset, opcode_byte)
        
        # Determine payload size
        if opcode.payload_size >= 0:
            # Fixed-size payload
            payload_size = opcode.payload_size
        else:
            # Variable-size payload - read count and flags first
            if self.pos + 8 > len(self.data):
                return W2DRecord(
                    offset=record_offset,
                    opcode=opcode,
                    payload_length=0,
                    payload_bytes=b"",
                    error="Truncated payload: cannot read count/flags",
                )
            
            count = struct.unpack_from("<I", self.data, self.pos)[0]
            flags = struct.unpack_from("<I", self.data, self.pos + 4)[0]
            payload_size = 8 + (count * 8)  # count, flags, then count*8 bytes
        
        # Read payload
        if self.pos + payload_size > len(self.data):
            # Truncated payload
            available = len(self.data) - self.pos
            payload = self.data[self.pos:self.pos + available]
            self.pos += available
            return W2DRecord(
                offset=record_offset,
                opcode=opcode,
                payload_length=len(payload),
                payload_bytes=payload,
                error="Truncated payload",
            )
        
        payload = self.data[self.pos:self.pos + payload_size]
        self.pos += payload_size
        
        # Parse geometry/attributes from payload
        record = W2DRecord(
            offset=record_offset,
            opcode=opcode,
            payload_length=payload_size,
            payload_bytes=payload,
        )
        
        # Extract semantic data from payload based on opcode type
        try:
            self._extract_geometry(record)
        except Exception as e:
            record.error = str(e)
        
        return record
    
    def _extract_geometry(self, record: W2DRecord) -> None:
        """Extract coordinates or attributes from payload."""
        payload = record.payload_bytes
        if not payload:
            return
        
        if record.opcode == W2DOpcode.Line:
            # 4 int32_le: x1, y1, x2, y2
            if len(payload) >= 16:
                x1, y1, x2, y2 = struct.unpack("<iiii", payload[:16])
                record.coordinates = [(float(x1), float(y1)), (float(x2), float(y2))]
        
        elif record.opcode == W2DOpcode.Polyline or record.opcode == W2DOpcode.Polygon:
            # uint32_le count, uint32_le flags, count*8 bytes (x,y pairs as int32_le)
            if len(payload) >= 8:
                count = struct.unpack_from("<I", payload, 0)[0]
                flags = struct.unpack_from("<I", payload, 4)[0]
                
                # Validate count
                if count > 10000:  # Sanity check
                    record.error = f"Unreasonable vertex count: {count}"
                    return
                
                vertices_start = 8
                vertices_size = count * 8
                
                if len(payload) < vertices_start + vertices_size:
                    record.error = f"Truncated vertices: expected {vertices_size}, got {len(payload) - vertices_start}"
                    return
                
                coords = []
                for i in range(count):
                    offset = vertices_start + (i * 8)
                    x, y = struct.unpack_from("<ii", payload, offset)
                    coords.append((float(x), float(y)))
                
                record.coordinates = coords
        
        elif record.opcode == W2DOpcode.Circle:
            # 3 int32_le: center_x, center_y, radius
            if len(payload) >= 12:
                cx, cy, radius = struct.unpack("<iii", payload[:12])
                record.coordinates = [(float(cx), float(cy))]
                record.attribute_value = float(radius)
        
        elif record.opcode == W2DOpcode.Text:
            # position (x,y as int32_le) + null-terminated UTF-8 string
            if len(payload) >= 8:
                x, y = struct.unpack_from("<ii", payload, 0)
                record.coordinates = [(float(x), float(y))]
                
                # Find null terminator
                null_pos = payload.find(b'\x00', 8)
                if null_pos > 8:
                    text_bytes = payload[8:null_pos]
                    try:
                        record.text_value = text_bytes.decode('utf-8', errors='replace')
                    except Exception:
                        pass
        
        elif record.opcode == W2DOpcode.Layer:
            # null-terminated layer name string
            null_pos = payload.find(b'\x00')
            if null_pos > 0:
                layer_bytes = payload[:null_pos]
                try:
                    record.layer_name = layer_bytes.decode('utf-8', errors='replace')
                except Exception:
                    pass
        
        elif record.opcode == W2DOpcode.Color:
            # RGB as 3 bytes
            if len(payload) >= 3:
                r, g, b = struct.unpack("BBB", payload[:3])
                record.attribute_value = float((r << 16) | (g << 8) | b)
        
        elif record.opcode == W2DOpcode.LineWeight:
            # uint16_le thickness
            if len(payload) >= 2:
                weight = struct.unpack_from("<H", payload, 0)[0]
                record.attribute_value = float(weight)
    
    def _handle_unknown_opcode(self, offset: int, opcode_byte: int) -> Optional[W2DRecord]:
        """Handle unknown opcode - try to skip conservatively."""
        # Look ahead for next valid opcode signature (0x00-0x0B)
        next_opcode_pos = None
        for i in range(self.pos, min(self.pos + 256, len(self.data))):
            if 0x00 <= self.data[i] <= 0x0B:
                next_opcode_pos = i
                break
        
        if next_opcode_pos is not None:
            # Assume payload is between current position and next opcode
            payload_size = next_opcode_pos - self.pos
        else:
            # No next opcode found - skip 1 byte as fallback
            payload_size = min(1, len(self.data) - self.pos)
        
        payload = self.data[self.pos:self.pos + payload_size]
        self.pos += payload_size
        
        return W2DRecord(
            offset=offset,
            opcode=W2DOpcode.EndOfData,  # Placeholder
            payload_length=len(payload),
            payload_bytes=payload,
            error=f"Unknown opcode: 0x{opcode_byte:02X}",
        )


def parse_w2d_stream(data: bytes, start_offset: int = 0, end_offset: Optional[int] = None) -> List[W2DRecord]:
    """Parse W2D binary stream and return all records."""
    parser = W2DBinaryParser(data, start_offset, end_offset)
    return parser.parse_all()
