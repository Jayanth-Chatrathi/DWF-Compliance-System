"""
Proper W2D binary parser following DWF specification from paulbourke.net/dataformats/whip/

This parser implements the official DWF single-byte binary opcodes for W2D geometry.
All coordinates are 32-bit signed little-endian integers (relative coordinates).
"""

import struct
from dataclasses import dataclass
from typing import List, Tuple, Optional, BinaryIO
from enum import Enum

class DrawingOpcode(Enum):
    """DWF single-byte drawing opcodes"""
    # Format: opcode_byte: (name, operand_format_description)
    # Line with signed shorts: <S><S><S><S> = 4 signed shorts = 8 bytes
    DRAW_LINE = 0x0C  # x1, y1, x2, y2 (4 signed shorts)
    
    # Polyline: <B>[<US>][<S><S>]+ = 1 byte count + optional US + pairs of signed shorts
    DRAW_POLYLINE = 0x10  # count, [US_opt], then coordinates
    
    # Circle: <S><S><US> = x, y, radius (2 signed shorts + 1 unsigned short)
    DRAW_CIRCLE = 0x12  # cx, cy, radius
    
    # Polytriangle: <B>[<US>][<S><S>]+ = similar to polyline
    DRAW_POLYTRIANGLE = 0x14
    
    # Set Color (binary): <B> = RGB packed in 1 byte or extended
    SET_COLOR = 0xC3  # color byte
    
    # Draw Polyline with long integers: <B>[<US>][<L><L>]+
    DRAW_POLYLINE_LONG = 0x70  # count, [US_opt], then long coordinates
    
    # Draw Line with long integers: <L><L><L><L>
    DRAW_LINE_LONG = 0x6C  # x1, y1, x2, y2 (4 signed longs)

@dataclass
class Point:
    x: float
    y: float

@dataclass
class DrawCommand:
    opcode: int
    type_name: str
    points: Optional[List[Point]] = None
    color: Optional[int] = None
    radius: Optional[float] = None
    
    def __str__(self):
        if self.type_name == "LINE" and self.points:
            return f"LINE: {self.points[0]} -> {self.points[1]}"
        elif self.type_name == "POLYLINE" and self.points:
            return f"POLYLINE: {len(self.points)} points"
        elif self.type_name == "CIRCLE" and self.points and self.radius:
            return f"CIRCLE: center={self.points[0]}, radius={self.radius}"
        elif self.type_name == "COLOR":
            return f"SET_COLOR: {hex(self.color)}"
        else:
            return f"{self.type_name}"

class ProperW2DParser:
    """Parses W2D binary stream according to DWF specification"""
    
    def __init__(self, binary_data: bytes):
        self.data = binary_data
        self.pos = 0
        self.current_x = 0  # For relative coordinate tracking
        self.current_y = 0
        
    def read_bytes(self, n: int) -> bytes:
        """Read n bytes from current position"""
        if self.pos + n > len(self.data):
            raise EOFError(f"Not enough data: need {n} bytes, have {len(self.data)-self.pos}")
        result = self.data[self.pos:self.pos+n]
        self.pos += n
        return result
    
    def read_byte(self) -> int:
        """Read one byte"""
        return self.read_bytes(1)[0]
    
    def read_short(self) -> int:
        """Read signed short (2 bytes, little-endian)"""
        return struct.unpack('<h', self.read_bytes(2))[0]
    
    def read_ushort(self) -> int:
        """Read unsigned short (2 bytes, little-endian)"""
        return struct.unpack('<H', self.read_bytes(2))[0]
    
    def read_long(self) -> int:
        """Read signed long (4 bytes, little-endian)"""
        return struct.unpack('<i', self.read_bytes(4))[0]
    
    def read_ulong(self) -> int:
        """Read unsigned long (4 bytes, little-endian)"""
        return struct.unpack('<I', self.read_bytes(4))[0]
    
    def relative_to_absolute(self, relative_x: int, relative_y: int) -> Tuple[int, int]:
        """Convert relative coordinates to absolute"""
        abs_x = self.current_x + relative_x
        abs_y = self.current_y + relative_y
        self.current_x = abs_x
        self.current_y = abs_y
        return abs_x, abs_y
    
    def parse_draw_line_short(self) -> DrawCommand:
        """Parse DRAW_LINE opcode: <S><S><S><S>"""
        dx1 = self.read_short()
        dy1 = self.read_short()
        dx2 = self.read_short()
        dy2 = self.read_short()
        
        # Convert to absolute
        x1, y1 = self.relative_to_absolute(dx1, dy1)
        x2, y2 = self.relative_to_absolute(dx2, dy2)
        
        return DrawCommand(
            opcode=0x0C,
            type_name="LINE",
            points=[Point(x1, y1), Point(x2, y2)]
        )
    
    def parse_draw_line_long(self) -> DrawCommand:
        """Parse DRAW_LINE_LONG opcode: <L><L><L><L>"""
        dx1 = self.read_long()
        dy1 = self.read_long()
        dx2 = self.read_long()
        dy2 = self.read_long()
        
        # Convert to absolute
        x1, y1 = self.relative_to_absolute(dx1, dy1)
        x2, y2 = self.relative_to_absolute(dx2, dy2)
        
        return DrawCommand(
            opcode=0x6C,
            type_name="LINE",
            points=[Point(x1, y1), Point(x2, y2)]
        )
    
    def parse_draw_polyline_short(self) -> DrawCommand:
        """Parse DRAW_POLYLINE opcode: <B>[<US>][<S><S>]+"""
        count = self.read_byte()
        
        # Optional US (unsigned short) for attributes
        # We need to check if next data looks like coordinates or attributes
        # For now, read count pairs of signed shorts
        points = []
        
        for i in range(count):
            dx = self.read_short()
            dy = self.read_short()
            x, y = self.relative_to_absolute(dx, dy)
            points.append(Point(x, y))
        
        return DrawCommand(
            opcode=0x10,
            type_name="POLYLINE",
            points=points
        )
    
    def parse_draw_polyline_long(self) -> DrawCommand:
        """Parse DRAW_POLYLINE_LONG opcode: <B>[<US>][<L><L>]+"""
        count = self.read_byte()
        
        # Optional US (unsigned short) for attributes
        # Try to read it cautiously
        points = []
        
        for i in range(count):
            dx = self.read_long()
            dy = self.read_long()
            x, y = self.relative_to_absolute(dx, dy)
            points.append(Point(x, y))
        
        return DrawCommand(
            opcode=0x70,
            type_name="POLYLINE",
            points=points
        )
    
    def parse_draw_circle(self) -> DrawCommand:
        """Parse DRAW_CIRCLE opcode: <S><S><US>"""
        dx = self.read_short()
        dy = self.read_short()
        radius = self.read_ushort()
        
        # Convert to absolute
        x, y = self.relative_to_absolute(dx, dy)
        
        return DrawCommand(
            opcode=0x12,
            type_name="CIRCLE",
            points=[Point(x, y)],
            radius=radius
        )
    
    def parse_set_color(self) -> DrawCommand:
        """Parse SET_COLOR opcode: <B>"""
        color = self.read_byte()
        return DrawCommand(
            opcode=0xC3,
            type_name="COLOR",
            color=color
        )
    
    def parse_command(self) -> Optional[DrawCommand]:
        """Parse next command from stream"""
        if self.pos >= len(self.data):
            return None
        
        try:
            opcode = self.read_byte()
        except EOFError:
            return None
        
        try:
            if opcode == 0x0C:  # DRAW_LINE (short)
                return self.parse_draw_line_short()
            elif opcode == 0x6C:  # DRAW_LINE_LONG
                return self.parse_draw_line_long()
            elif opcode == 0x10:  # DRAW_POLYLINE (short)
                return self.parse_draw_polyline_short()
            elif opcode == 0x70:  # DRAW_POLYLINE_LONG
                return self.parse_draw_polyline_long()
            elif opcode == 0x12:  # DRAW_CIRCLE
                return self.parse_draw_circle()
            elif opcode == 0xC3:  # SET_COLOR
                return self.parse_set_color()
            else:
                # Unknown opcode - return it as unknown
                return DrawCommand(
                    opcode=opcode,
                    type_name=f"UNKNOWN(0x{opcode:02X})"
                )
        except EOFError:
            # Not enough data for this opcode
            return None
    
    def parse_all(self) -> List[DrawCommand]:
        """Parse all commands in the stream"""
        commands = []
        while self.pos < len(self.data):
            try:
                cmd = self.parse_command()
                if cmd:
                    commands.append(cmd)
                else:
                    break
            except Exception as e:
                print(f"Error parsing at position {self.pos}: {e}")
                break
        return commands

def parse_w2d_file(w2d_path: str, geometry_start: int = 768) -> Tuple[List[DrawCommand], int]:
    """Parse a W2D binary file
    
    W2D files extracted from DWF have:
    - Bytes 0-768: ASCII header and metadata
    - Bytes 768+: Binary geometry data
    """
    with open(w2d_path, 'rb') as f:
        data = f.read()
    
    # Skip ASCII header to geometry region
    geometry_data = data[geometry_start:]
    
    parser = ProperW2DParser(geometry_data)
    commands = parser.parse_all()
    return commands, len(geometry_data)

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        w2d_path = sys.argv[1]
        commands, file_size = parse_w2d_file(w2d_path)
        print(f"Parsed {len(commands)} commands from {file_size} bytes")
        for i, cmd in enumerate(commands[:20]):
            print(f"  {i}: {cmd}")
