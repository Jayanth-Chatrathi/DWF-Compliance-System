#pragma once

#include "dwf_container.h"

#include <cstdint>
#include <string>
#include <vector>

namespace dwf_extractor {

/// Parses W2D (drawing) sections from DWF containers.
/// W2D is a binary format containing drawing instructions (opcodes).
/// 
/// INCREMENTAL PARSING STRATEGY:
/// - Opcodes are identified and logged with raw bytes
/// - Unknown opcodes expose their payload for manual analysis
/// - New handlers are added one-at-a-time from real DWF samples
/// - Each handler is self-contained and easily testable
/// - Modular architecture allows growth without refactoring core parser
class W2dParser {
public:
    /// Constructs a parser for the supplied DWF container.
    explicit W2dParser(DwfContainer& container);

    /// Parses all W2D sections discovered in the container.
    /// - Identifies opcodes and their raw bytes
    /// - Logs opcode information for discovery and debugging
    /// - Routes known opcodes to handlers, logs unknown opcodes with payload
    /// Returns true on success, false on error (check error_message()).
    bool parse();

    /// Returns the last error message.
    const std::string& error_message() const;
    
    /// Returns count of opcodes encountered (known and unknown).
    int opcode_count() const { return opcode_count_; }
    
    /// Returns count of unknown opcodes discovered.
    int unknown_opcode_count() const { return unknown_opcode_count_; }
    
    /// Exports opcode discovery statistics as JSON for analysis.
    /// Returns a JSON object with discovered opcode information.
    std::string export_opcode_discovery() const;

    // Geometry access - returns placeholder/parsed geometry objects
    /// Returns all parsed lines.
    const std::vector<Line>& lines() const { return lines_; }
    /// Returns all parsed polylines.
    const std::vector<Polyline>& polylines() const { return polylines_; }
    /// Returns all parsed polygons.
    const std::vector<Polygon>& polygons() const { return polygons_; }
    /// Returns all parsed circles.
    const std::vector<Circle>& circles() const { return circles_; }
    /// Returns all parsed text elements.
    const std::vector<Text>& texts() const { return texts_; }
    /// Returns all parsed layers.
    const std::vector<Layer>& layers() const { return layers_; }
    /// Returns all parsed dimensions.
    const std::vector<Dimension>& dimensions() const { return dimensions_; }

private:
    /// W2D opcode identifiers (known and estimated from format documentation)
    enum class Opcode : std::uint8_t {
        EndOfData = 0x00,
        Line = 0x01,
        Polyline = 0x02,
        Polygon = 0x03,
        Circle = 0x04,
        EllipticalArc = 0x05,
        Text = 0x06,
        Layer = 0x07,
        Color = 0x08,
        LineWeight = 0x09,
        LineStyle = 0x0A,
        Fill = 0x0B,
        // More opcodes can be added as they are discovered
    };

    /// FIX #5: Opcode Specification Database
    /// Defines binary format, payload size, and semantics for each opcode.
    /// Used to correctly advance parser position and validate payload structure.
    struct OpcodeSpec {
        std::uint8_t opcode;
        std::string name;
        int payload_size;  // Bytes after opcode byte. -1 if variable (read from data)
        std::string description;
    };

    /// Lookup table for all known W2D opcodes
    /// Enables parser to know payload boundaries without format specification
    static const std::vector<OpcodeSpec> OPCODE_SPECS;

    /// Get specification for opcode, or nullptr if unknown
    const OpcodeSpec* get_opcode_spec(std::uint8_t opcode) const;

    /// Reads the next opcode from the supplied data at the given position.
    /// Returns the opcode value and advances pos to the next opcode.
    /// Returns 0xFF if data is exhausted.
    std::uint8_t read_opcode(const std::vector<std::uint8_t>& data, size_t& pos) const;

    /// Dispatches an opcode to its handler function.
    /// Returns true on success, false on unrecoverable error.
    bool dispatch(std::uint8_t opcode, const std::vector<std::uint8_t>& data, size_t& pos);

    // Opcode handler functions - each implements parsing for a specific opcode
    // All currently return "Not Implemented" placeholder

    /// Handles line segment drawing command.
    bool parse_line(const std::vector<std::uint8_t>& data, size_t& pos);

    /// Handles polyline (connected line segments) command.
    bool parse_polyline(const std::vector<std::uint8_t>& data, size_t& pos);

    /// Handles filled polygon command.
    bool parse_polygon(const std::vector<std::uint8_t>& data, size_t& pos);

    /// Handles circle drawing command.
    bool parse_circle(const std::vector<std::uint8_t>& data, size_t& pos);

    /// Handles elliptical arc drawing command.
    bool parse_elliptical_arc(const std::vector<std::uint8_t>& data, size_t& pos);

    /// Handles text rendering command.
    bool parse_text(const std::vector<std::uint8_t>& data, size_t& pos);

    /// Handles layer definition command.
    bool parse_layer(const std::vector<std::uint8_t>& data, size_t& pos);

    /// Handles color setting command.
    bool parse_color(const std::vector<std::uint8_t>& data, size_t& pos);

    /// Handles line weight (thickness) setting command.
    bool parse_line_weight(const std::vector<std::uint8_t>& data, size_t& pos);

    /// Handles line style (dashing) setting command.
    bool parse_line_style(const std::vector<std::uint8_t>& data, size_t& pos);

    /// Handles fill/fill pattern setting command.
    bool parse_fill(const std::vector<std::uint8_t>& data, size_t& pos);

    /// Formats raw bytes as hex string for logging (e.g., "FF 01 02 03").
    /// Limits output to max_bytes (default 16) to avoid log spam.
    std::string format_hex_bytes(const std::vector<std::uint8_t>& data, size_t start_pos, 
                                  size_t max_bytes = 16) const;

    /// Handles unknown opcode: logs raw bytes and stores for analysis.
    /// Conservative skip strategy prevents infinite loops on binary data.
    bool handle_unknown_opcode(std::uint8_t opcode, const std::vector<std::uint8_t>& data, size_t& pos);

    DwfContainer& container_;
    std::string error_message_;

    // Discovery counters for incremental parser development
    int opcode_count_ = 0;
    int unknown_opcode_count_ = 0;

    // Parsed geometry objects
    std::vector<Line> lines_;
    std::vector<Polyline> polylines_;
    std::vector<Polygon> polygons_;
    std::vector<Circle> circles_;
    std::vector<Text> texts_;
    std::vector<Layer> layers_;
    std::vector<Dimension> dimensions_;
    
    /// Storage for unknown opcodes discovered during parsing
    /// Maps opcode value to list of raw byte payloads encountered
    struct UnknownOpcodeInfo {
        std::uint8_t opcode;
        std::vector<std::uint8_t> raw_bytes;
        size_t occurrence_count;
    };
    std::vector<UnknownOpcodeInfo> discovered_opcodes_;
};

}  // namespace dwf_extractor
