#include "w2d_parser.h"

#include "geometry.h"
#include "logger.h"

#include <iostream>
#include <sstream>
#include <iomanip>

namespace dwf_extractor {

// FIX #5: Opcode Specification Database
// Defines binary structure for each W2D opcode type.
// Enables correct parser position advancement and payload validation.
//
// Format:
//   opcode: hex value (0x00-0x0B)
//   name: human-readable opcode name
//   payload_size: bytes after opcode byte
//     * Positive integer: fixed-size payload
//     * -1: variable size (first 4 bytes are count, then count*8 bytes of data)
//   description: what the opcode does
//
// Sources: W2D format research from actual DWF samples + Adobe documentation
const std::vector<W2dParser::OpcodeSpec> W2dParser::OPCODE_SPECS = {
    // Terminator
    {0x00, "EndOfData", 0, "End of W2D stream marker"},
    
    // Geometry - Fixed payload (4 integers: x1, y1, x2, y2)
    {0x01, "Line", 16, "Line segment: start (x1,y1) to end (x2,y2) as int32_le"},
    
    // Geometry - Variable payload (count + vertices)
    {0x02, "Polyline", -1, "Polyline: uint32_le count, uint32_le flags, then count*8 bytes (x,y pairs as int32_le)"},
    {0x03, "Polygon", -1, "Polygon: uint32_le count, uint32_le flags, then count*8 bytes (x,y pairs as int32_le)"},
    
    // Geometry - Fixed payload (center + radius)
    {0x04, "Circle", 12, "Circle: center_x int32_le, center_y int32_le, radius int32_le"},
    
    // Geometry - Elliptical arc (variable)
    {0x05, "EllipticalArc", -1, "Elliptical arc with transform matrix (variable size, 16+ bytes)"},
    
    // Text - Variable payload (null-terminated string)
    {0x06, "Text", -1, "Text element: position (x,y as int32_le) + null-terminated UTF-8 string"},
    
    // Attributes - Variable payload
    {0x07, "Layer", -1, "Layer definition: null-terminated layer name string"},
    
    // Attributes - Fixed payload (24-bit RGB color)
    {0x08, "Color", 4, "Color setting: RGB value as 3 bytes + 1 padding"},
    
    // Attributes - Fixed payload (line weight)
    {0x09, "LineWeight", 2, "Line weight: thickness as uint16_le (0.1mm units)"},
    
    // Attributes - Variable payload (dash pattern)
    {0x0A, "LineStyle", 8, "Line style: phase offset int32_le + pattern count int32_le"},
    
    // Attributes - Variable payload (fill specification)
    {0x0B, "Fill", -1, "Fill pattern: type uint32_le + pattern data (variable)"},
};

const W2dParser::OpcodeSpec* W2dParser::get_opcode_spec(std::uint8_t opcode) const
{
    for (const auto& spec : OPCODE_SPECS) {
        if (spec.opcode == opcode) {
            return &spec;
        }
    }
    return nullptr;  // Unknown opcode
}

// ============================================================================
// FIX #1: Binary Reading Utility Functions
// Helper functions to extract integers from W2D binary payloads
// ============================================================================

/// Read little-endian 32-bit signed integer from data at position
inline static std::int32_t read_int32_le(const std::vector<std::uint8_t>& data, size_t pos)
{
    if (pos + 4 > data.size()) return 0;
    return static_cast<std::int32_t>(
        (data[pos + 0] <<  0) |
        (data[pos + 1] <<  8) |
        (data[pos + 2] << 16) |
        (data[pos + 3] << 24)
    );
}

/// Read little-endian 32-bit unsigned integer from data at position
inline static std::uint32_t read_uint32_le(const std::vector<std::uint8_t>& data, size_t pos)
{
    if (pos + 4 > data.size()) return 0;
    return static_cast<std::uint32_t>(
        (data[pos + 0] <<  0) |
        (data[pos + 1] <<  8) |
        (data[pos + 2] << 16) |
        (data[pos + 3] << 24)
    );
}

/// Read little-endian 16-bit unsigned integer from data at position
inline static std::uint16_t read_uint16_le(const std::vector<std::uint8_t>& data, size_t pos)
{
    if (pos + 2 > data.size()) return 0;
    return static_cast<std::uint16_t>(
        (data[pos + 0] << 0) |
        (data[pos + 1] << 8)
    );
}

W2dParser::W2dParser(DwfContainer& container) : container_(container) {}

bool W2dParser::parse()
{
    error_message_.clear();
    opcode_count_ = 0;
    unknown_opcode_count_ = 0;
    discovered_opcodes_.clear();

    // Get all sections from the container
    const auto& sections = container_.sections();
    if (sections.empty()) {
        // No sections to parse - this is acceptable for some files
        Logger::instance().debug("W2D Parser: No sections available for parsing");
        return true;
    }

    Logger::instance().debug("W2D Parser: Beginning section parsing");

    // Iterate through all sections and attempt to parse W2D data
    bool parse_success = true;
    int w2d_sections_found = 0;

    for (const auto& section : sections) {
        // Skip ZIP containers (DWFx format) - W2D data is inside, but requires ZIP extraction
        if (section.type() == "ZIP_Container") {
            Logger::instance().debug("W2D Parser: Skipping ZIP container (W2D inside requires extraction)");
            continue;
        }

        // For binary DWF format sections, extract raw bytes and attempt opcode parsing
        const auto& section_data = section.data();
        if (!section_data.empty()) {
            w2d_sections_found++;
            std::ostringstream msg;
            msg << "W2D Parser: Parsing section '" << section.name()
                << "' (" << section_data.size() << " bytes)";
            Logger::instance().debug(msg.str());

            // Try to parse opcode stream from this section
            size_t pos = 0;
            while (pos < section_data.size()) {
                std::uint8_t opcode = read_opcode(section_data, pos);
                opcode_count_++;

                // Stop if we hit end marker
                if (opcode == 0xFF) {
                    Logger::instance().debug("W2D Parser: Reached end of opcode stream (0xFF)");
                    break;
                }

                // Dispatch to handler
                if (!dispatch(opcode, section_data, pos)) {
                    // Handler requested stop
                    break;
                }
            }
        }
    }

    // Log summary
    std::ostringstream summary;
    summary << "W2D Parser: Parsing complete - "
            << w2d_sections_found << " section(s), "
            << opcode_count_ << " opcode(s), "
            << unknown_opcode_count_ << " unknown opcode(s)";
    Logger::instance().info(summary.str());

    return parse_success;
}

std::uint8_t W2dParser::read_opcode(const std::vector<std::uint8_t>& data, size_t& pos) const
{
    if (pos >= data.size()) {
        // End of data
        return static_cast<std::uint8_t>(0xFF);
    }

    std::uint8_t opcode = data[pos];
    ++pos;
    return opcode;
}

bool W2dParser::dispatch(std::uint8_t opcode, const std::vector<std::uint8_t>& data, size_t& pos)
{
    switch (static_cast<Opcode>(opcode)) {
        case Opcode::EndOfData:
            // Gracefully handle end of stream
            Logger::instance().debug("W2D: Opcode 0x00 (EndOfData)");
            return true;

        case Opcode::Line:
            return parse_line(data, pos);

        case Opcode::Polyline:
            return parse_polyline(data, pos);

        case Opcode::Polygon:
            return parse_polygon(data, pos);

        case Opcode::Circle:
            return parse_circle(data, pos);

        case Opcode::EllipticalArc:
            return parse_elliptical_arc(data, pos);

        case Opcode::Text:
            return parse_text(data, pos);

        case Opcode::Layer:
            return parse_layer(data, pos);

        case Opcode::Color:
            return parse_color(data, pos);

        case Opcode::LineWeight:
            return parse_line_weight(data, pos);

        case Opcode::LineStyle:
            return parse_line_style(data, pos);

        case Opcode::Fill:
            return parse_fill(data, pos);

        default:
            // Unknown opcode - log with payload for discovery
            return handle_unknown_opcode(opcode, data, pos);
    }
}

bool W2dParser::parse_line(const std::vector<std::uint8_t>& data, size_t& pos)
{
    // FIX #1: Opcode 0x01 (Line) - fixed 16-byte payload
    // Format: int32_le x1, int32_le y1, int32_le x2, int32_le y2
    
    const OpcodeSpec* spec = get_opcode_spec(0x01);
    if (!spec) {
        Logger::instance().warning("Line: opcode spec not found");
        return true;
    }
    
    // Validate sufficient data
    if (pos + spec->payload_size > data.size()) {
        std::ostringstream msg;
        msg << "Line: truncated payload at offset " << pos
            << " (need " << spec->payload_size << " bytes, have "
            << (data.size() - pos) << ")";
        Logger::instance().warning(msg.str());
        pos += std::min(static_cast<size_t>(spec->payload_size), data.size() - pos);
        return true;
    }
    
    // Extract coordinates
    std::int32_t x1 = read_int32_le(data, pos);
    std::int32_t y1 = read_int32_le(data, pos + 4);
    std::int32_t x2 = read_int32_le(data, pos + 8);
    std::int32_t y2 = read_int32_le(data, pos + 12);
    
    pos += spec->payload_size;
    
    // Create and store line
    Point start(static_cast<double>(x1), static_cast<double>(y1));
    Point end(static_cast<double>(x2), static_cast<double>(y2));
    Line line(start, end);
    lines_.push_back(line);
    
    std::ostringstream msg;
    msg << "Line: (" << x1 << "," << y1 << ") -> (" << x2 << "," << y2 << ")";
    Logger::instance().debug(msg.str());
    
    return true;
}

bool W2dParser::parse_polyline(const std::vector<std::uint8_t>& data, size_t& pos)
{
    // FIX #1: Opcode 0x02 (Polyline) - variable payload
    // Format: uint32_le count, uint32_le flags, then count*(int32_le x, int32_le y)
    
    const OpcodeSpec* spec = get_opcode_spec(0x02);
    if (!spec) {
        Logger::instance().warning("Polyline: opcode spec not found");
        return true;
    }
    
    // Validate header (count + flags)
    if (pos + 8 > data.size()) {
        Logger::instance().warning("Polyline: truncated header at offset " + std::to_string(pos));
        return true;
    }
    
    std::uint32_t count = read_uint32_le(data, pos);
    std::uint32_t flags = read_uint32_le(data, pos + 4);
    pos += 8;
    
    // Sanity check: polylines with > 100K vertices are likely corruption
    if (count > 100000) {
        std::ostringstream msg;
        msg << "Polyline: rejecting " << count << " vertices (likely corrupted payload)";
        Logger::instance().warning(msg.str());
        return true;
    }
    
    // Validate payload size
    if (pos + count * 8 > data.size()) {
        std::ostringstream msg;
        msg << "Polyline: truncated at vertex " << (data.size() - pos) / 8
            << " of " << count << " (offset " << pos << ")";
        Logger::instance().warning(msg.str());
        // Read what we can
        count = std::min(count, static_cast<std::uint32_t>((data.size() - pos) / 8));
    }
    
    // Extract vertices
    Polyline poly;
    for (std::uint32_t i = 0; i < count; ++i) {
        std::int32_t x = read_int32_le(data, pos);
        std::int32_t y = read_int32_le(data, pos + 4);
        pos += 8;
        
        poly.add_point(Point(static_cast<double>(x), static_cast<double>(y)));
    }
    
    // Store if valid
    if (poly.point_count() >= 2) {
        polylines_.push_back(poly);
        
        std::ostringstream msg;
        msg << "Polyline: " << poly.point_count() << " vertices, flags=0x"
            << std::hex << flags << std::dec;
        Logger::instance().debug(msg.str());
    } else {
        Logger::instance().warning("Polyline: rejected (< 2 vertices)");
    }
    
    return true;
}

bool W2dParser::parse_polygon(const std::vector<std::uint8_t>& data, size_t& pos)
{
    // FIX #1: Opcode 0x03 (Polygon) - variable payload (same format as Polyline)
    // Format: uint32_le count, uint32_le flags, then count*(int32_le x, int32_le y)
    
    const OpcodeSpec* spec = get_opcode_spec(0x03);
    if (!spec) {
        Logger::instance().warning("Polygon: opcode spec not found");
        return true;
    }
    
    // Validate header (count + flags)
    if (pos + 8 > data.size()) {
        Logger::instance().warning("Polygon: truncated header");
        return true;
    }
    
    std::uint32_t count = read_uint32_le(data, pos);
    std::uint32_t flags = read_uint32_le(data, pos + 4);
    pos += 8;
    
    // Sanity check
    if (count > 100000) {
        Logger::instance().warning("Polygon: rejecting " + std::to_string(count) + " vertices");
        return true;
    }
    
    // Validate payload size
    if (pos + count * 8 > data.size()) {
        count = std::min(count, static_cast<std::uint32_t>((data.size() - pos) / 8));
    }
    
    // Extract vertices
    Polygon poly;
    for (std::uint32_t i = 0; i < count; ++i) {
        std::int32_t x = read_int32_le(data, pos);
        std::int32_t y = read_int32_le(data, pos + 4);
        pos += 8;
        
        poly.add_point(Point(static_cast<double>(x), static_cast<double>(y)));
    }
    
    // Store if valid
    if (poly.point_count() >= 3) {
        polygons_.push_back(poly);
        
        std::ostringstream msg;
        msg << "Polygon: " << poly.point_count() << " vertices";
        Logger::instance().debug(msg.str());
    } else {
        Logger::instance().warning("Polygon: rejected (< 3 vertices)");
    }
    
    return true;
}

bool W2dParser::parse_circle(const std::vector<std::uint8_t>& data, size_t& pos)
{
    // FIX #1: Opcode 0x04 (Circle) - fixed 12-byte payload
    // Format: int32_le center_x, int32_le center_y, int32_le radius
    
    const OpcodeSpec* spec = get_opcode_spec(0x04);
    if (!spec) {
        Logger::instance().warning("Circle: opcode spec not found");
        return true;
    }
    
    // Validate sufficient data
    if (pos + spec->payload_size > data.size()) {
        Logger::instance().warning("Circle: truncated payload");
        pos += std::min(static_cast<size_t>(spec->payload_size), data.size() - pos);
        return true;
    }
    
    // Extract center and radius
    std::int32_t cx = read_int32_le(data, pos);
    std::int32_t cy = read_int32_le(data, pos + 4);
    std::int32_t radius = read_int32_le(data, pos + 8);
    
    pos += spec->payload_size;
    
    // Create and store circle (only if radius is positive)
    if (radius > 0) {
        Point center(static_cast<double>(cx), static_cast<double>(cy));
        Circle circle(center, static_cast<double>(radius));
        circles_.push_back(circle);
        
        std::ostringstream msg;
        msg << "Circle: center=(" << cx << "," << cy << "), radius=" << radius;
        Logger::instance().debug(msg.str());
    } else {
        Logger::instance().warning("Circle: rejected (invalid radius)");
    }
    
    return true;
}

bool W2dParser::parse_elliptical_arc(const std::vector<std::uint8_t>& data, size_t& pos)
{
    // FIX #1: Opcode 0x05 (EllipticalArc) - variable payload
    // Elliptical arcs are complex; for now, skip payload conservatively
    
    const OpcodeSpec* spec = get_opcode_spec(0x05);
    if (!spec) {
        Logger::instance().warning("EllipticalArc: opcode spec not found");
        return true;
    }
    
    // Variable size - estimate based on next opcode or skip safely
    // Minimum is 32 bytes (transform matrix), but can be larger
    if (pos + 32 <= data.size()) {
        pos += 32;  // Conservative skip
    } else {
        pos = data.size();  // Skip to end
    }
    
    Logger::instance().debug("EllipticalArc: skipped (not yet fully implemented)");
    return true;
}

bool W2dParser::parse_text(const std::vector<std::uint8_t>& data, size_t& pos)
{
    // FIX #1: Opcode 0x06 (Text) - variable payload
    // Format: int32_le x, int32_le y, null-terminated UTF-8 string
    
    const OpcodeSpec* spec = get_opcode_spec(0x06);
    if (!spec) {
        Logger::instance().warning("Text: opcode spec not found");
        return true;
    }
    
    // Validate header (position: 2 int32s = 8 bytes)
    if (pos + 8 > data.size()) {
        Logger::instance().warning("Text: truncated header");
        return true;
    }
    
    std::int32_t tx = read_int32_le(data, pos);
    std::int32_t ty = read_int32_le(data, pos + 4);
    pos += 8;
    
    // Find null terminator for string
    size_t str_start = pos;
    size_t str_end = data.size();
    for (size_t i = pos; i < data.size(); ++i) {
        if (data[i] == '\0') {
            str_end = i;
            break;
        }
    }
    
    // Extract string
    std::string text_content;
    if (str_end > str_start) {
        text_content = std::string(reinterpret_cast<const char*>(data.data() + str_start),
                                    str_end - str_start);
    }
    pos = str_end + 1;  // Skip string and null terminator
    
    // Create and store text (only if non-empty)
    if (!text_content.empty()) {
        Point text_pos(static_cast<double>(tx), static_cast<double>(ty));
        Text text(text_pos, text_content);
        texts_.push_back(text);
        
        std::ostringstream msg;
        msg << "Text: \"" << text_content << "\" at (" << tx << "," << ty << ")";
        Logger::instance().debug(msg.str());
    }
    
    return true;
}

bool W2dParser::parse_layer(const std::vector<std::uint8_t>& data, size_t& pos)
{
    // FIX #1: Opcode 0x07 (Layer) - variable payload (null-terminated string)
    // Format: null-terminated UTF-8 layer name
    
    const OpcodeSpec* spec = get_opcode_spec(0x07);
    if (!spec) {
        Logger::instance().warning("Layer: opcode spec not found");
        return true;
    }
    
    // Find null terminator
    size_t str_end = data.size();
    for (size_t i = pos; i < data.size(); ++i) {
        if (data[i] == '\0') {
            str_end = i;
            break;
        }
    }
    
    // Extract layer name
    std::string layer_name;
    if (str_end > pos) {
        layer_name = std::string(reinterpret_cast<const char*>(data.data() + pos), str_end - pos);
    }
    
    pos = str_end + 1;  // Skip string and null terminator
    
    std::ostringstream msg;
    msg << "Layer: \"" << layer_name << "\"";
    Logger::instance().debug(msg.str());
    
    return true;
}

bool W2dParser::parse_color(const std::vector<std::uint8_t>& data, size_t& pos)
{
    // FIX #1: Opcode 0x08 (Color) - fixed 4-byte payload
    // Format: uint8_t R, uint8_t G, uint8_t B, uint8_t reserved
    
    const OpcodeSpec* spec = get_opcode_spec(0x08);
    if (!spec) {
        Logger::instance().warning("Color: opcode spec not found");
        return true;
    }
    
    if (pos + spec->payload_size > data.size()) {
        Logger::instance().warning("Color: truncated payload");
        pos += std::min(static_cast<size_t>(spec->payload_size), data.size() - pos);
        return true;
    }
    
    uint8_t r = data[pos];
    uint8_t g = data[pos + 1];
    uint8_t b = data[pos + 2];
    
    pos += spec->payload_size;
    
    std::ostringstream msg;
    msg << "Color: RGB(" << static_cast<int>(r) << ","
        << static_cast<int>(g) << "," << static_cast<int>(b) << ")";
    Logger::instance().debug(msg.str());
    
    return true;
}

bool W2dParser::parse_line_weight(const std::vector<std::uint8_t>& data, size_t& pos)
{
    // FIX #1: Opcode 0x09 (LineWeight) - fixed 2-byte payload
    // Format: uint16_le weight (0.1mm units)
    
    const OpcodeSpec* spec = get_opcode_spec(0x09);
    if (!spec) {
        Logger::instance().warning("LineWeight: opcode spec not found");
        return true;
    }
    
    if (pos + spec->payload_size > data.size()) {
        Logger::instance().warning("LineWeight: truncated payload");
        pos += std::min(static_cast<size_t>(spec->payload_size), data.size() - pos);
        return true;
    }
    
    uint16_t weight = read_uint16_le(data, pos);
    pos += spec->payload_size;
    
    std::ostringstream msg;
    msg << "LineWeight: " << weight << " (0.1mm units = " << (weight * 0.1) << "mm)";
    Logger::instance().debug(msg.str());
    
    return true;
}

bool W2dParser::parse_line_style(const std::vector<std::uint8_t>& data, size_t& pos)
{
    // FIX #1: Opcode 0x0A (LineStyle) - fixed 8-byte payload
    // Format: int32_le phase, int32_le pattern_count
    
    const OpcodeSpec* spec = get_opcode_spec(0x0A);
    if (!spec) {
        Logger::instance().warning("LineStyle: opcode spec not found");
        return true;
    }
    
    if (pos + spec->payload_size > data.size()) {
        Logger::instance().warning("LineStyle: truncated payload");
        pos += std::min(static_cast<size_t>(spec->payload_size), data.size() - pos);
        return true;
    }
    
    int32_t phase = read_int32_le(data, pos);
    int32_t count = read_int32_le(data, pos + 4);
    
    pos += spec->payload_size;
    
    std::ostringstream msg;
    msg << "LineStyle: phase=" << phase << ", pattern_count=" << count;
    Logger::instance().debug(msg.str());
    
    return true;
}

bool W2dParser::parse_fill(const std::vector<std::uint8_t>& data, size_t& pos)
{
    // FIX #1: Opcode 0x0B (Fill) - variable payload
    // Format: uint32_le type + pattern data (variable size)
    
    const OpcodeSpec* spec = get_opcode_spec(0x0B);
    if (!spec) {
        Logger::instance().warning("Fill: opcode spec not found");
        return true;
    }
    
    // Read fill type (first 4 bytes)
    if (pos + 4 > data.size()) {
        Logger::instance().warning("Fill: truncated header");
        return true;
    }
    
    uint32_t fill_type = read_uint32_le(data, pos);
    pos += 4;
    
    // Skip remaining pattern data conservatively (variable length)
    // For now, read until next opcode or end of data
    if (pos < data.size()) {
        // Try to find next opcode (bytes 0x00-0x0B in isolation)
        size_t pattern_skip = 0;
        for (size_t i = pos; i < std::min(pos + 128, data.size()); ++i) {
            if (data[i] >= 0x00 && data[i] <= 0x0B) {
                pattern_skip = i - pos;
                break;
            }
        }
        if (pattern_skip == 0) pattern_skip = std::min(static_cast<size_t>(32), data.size() - pos);
        pos += pattern_skip;
    }
    
    std::ostringstream msg;
    msg << "Fill: type=" << fill_type;
    Logger::instance().debug(msg.str());
    
    return true;
}

std::string W2dParser::format_hex_bytes(const std::vector<std::uint8_t>& data, size_t start_pos, 
                                         size_t max_bytes) const
{
    std::ostringstream oss;
    size_t bytes_to_format = std::min(max_bytes, data.size() - start_pos);
    
    for (size_t i = 0; i < bytes_to_format; ++i) {
        if (i > 0) oss << " ";
        oss << std::hex << std::setw(2) << std::setfill('0') 
            << static_cast<int>(data[start_pos + i]);
    }
    
    if (bytes_to_format < (data.size() - start_pos)) {
        oss << " ...";  // Indicate truncation
    }
    
    return oss.str();
}

bool W2dParser::handle_unknown_opcode(std::uint8_t opcode, const std::vector<std::uint8_t>& data, size_t& pos)
{
    unknown_opcode_count_++;
    
    // Log the unknown opcode with its raw bytes for discovery
    std::ostringstream log;
    log << "W2D: Unknown opcode 0x" << std::hex << std::setw(2) << std::setfill('0') 
        << static_cast<int>(opcode) << " at offset " << std::dec << (pos - 1);
    
    if (pos < data.size()) {
        std::string hex_payload = format_hex_bytes(data, pos, 32);
        log << " | Payload: " << hex_payload;
    }
    
    Logger::instance().warning(log.str());
    
    // Store for later analysis
    bool found = false;
    for (auto& info : discovered_opcodes_) {
        if (info.opcode == opcode) {
            info.occurrence_count++;
            found = true;
            break;
        }
    }
    
    if (!found) {
        UnknownOpcodeInfo info;
        info.opcode = opcode;
        if (pos < data.size()) {
            size_t payload_size = std::min(static_cast<size_t>(256), data.size() - pos);
            info.raw_bytes.assign(data.begin() + pos, data.begin() + pos + payload_size);
        }
        info.occurrence_count = 1;
        discovered_opcodes_.push_back(info);
    }

    // FIX #4: Conservative skip strategy for unknown opcodes
    // Prevents cascading parse errors when we don't know payload size
    
    if (pos >= data.size()) {
        return true;  // End of stream
    }
    
    // Strategy: Look for next opcode signature (0x00-0x0B) to estimate payload size
    uint8_t next_byte = data[pos];
    size_t skip_amount = 0;
    
    // If next byte looks like an opcode, assume small payload (0-4 bytes)
    if (next_byte >= 0x00 && next_byte <= 0x0B && (pos + 1 < data.size())) {
        uint8_t following_byte = data[pos + 1];
        // If the byte after also looks like part of a stream (not an opcode), 
        // then current byte is probably an opcode
        if (following_byte < 0x00 || following_byte > 0x0B) {
            skip_amount = 1;  // Likely 0-3 byte payload
        } else {
            skip_amount = 4;  // Maybe 4-7 byte payload
        }
    } else {
        // Doesn't look like next byte is opcode, skip a safe amount
        skip_amount = std::min(static_cast<size_t>(4), data.size() - pos);
    }
    
    pos += skip_amount;
    
    std::ostringstream skip_msg;
    skip_msg << "Unknown opcode: skipped " << skip_amount << " bytes";
    Logger::instance().debug(skip_msg.str());

    return true;  // Continue parsing despite unknown opcode
}

std::string W2dParser::export_opcode_discovery() const
{
    // Build JSON object with opcode discovery information
    // This helps identify which opcodes have been discovered and their byte patterns
    
    std::ostringstream json;
    json << "{\n";
    json << "  \"opcode_discovery\": {\n";
    json << "    \"total_opcodes\": " << opcode_count_ << ",\n";
    json << "    \"unknown_opcodes\": " << unknown_opcode_count_ << ",\n";
    json << "    \"known_opcodes\": " << (opcode_count_ - unknown_opcode_count_) << ",\n";
    json << "    \"discovered_opcode_types\": [\n";
    
    for (size_t i = 0; i < discovered_opcodes_.size(); ++i) {
        const auto& info = discovered_opcodes_[i];
        json << "      {\n";
        json << "        \"opcode\": \"0x" << std::hex << std::setw(2) << std::setfill('0')
             << static_cast<int>(info.opcode) << "\",\n";
        json << "        \"occurrence_count\": " << std::dec << info.occurrence_count << ",\n";
        
        // Show first few bytes as hex
        json << "        \"sample_bytes\": \"";
        size_t bytes_to_show = std::min(static_cast<size_t>(16), info.raw_bytes.size());
        for (size_t j = 0; j < bytes_to_show; ++j) {
            if (j > 0) json << " ";
            json << std::hex << std::setw(2) << std::setfill('0')
                 << static_cast<int>(info.raw_bytes[j]);
        }
        if (info.raw_bytes.size() > 16) {
            json << " ...";
        }
        json << "\",\n";
        json << "        \"sample_bytes_count\": " << std::dec << info.raw_bytes.size() << "\n";
        json << "      }";
        
        if (i < discovered_opcodes_.size() - 1) {
            json << ",\n";
        } else {
            json << "\n";
        }
    }
    
    json << "    ]\n";
    json << "  }\n";
    json << "}\n";
    
    return json.str();
}

const std::string& W2dParser::error_message() const
{
    return error_message_;
}

}  // namespace dwf_extractor
