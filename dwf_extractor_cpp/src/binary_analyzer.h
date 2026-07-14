#pragma once

#include <cstdint>
#include <string>
#include <vector>
#include <map>

namespace dwf_extractor {

/// Analyzes binary files to discover structure and content patterns.
/// Does NOT interpret structures - only reports what exists.
/// Produces structured discovery report for manual analysis.
class BinaryAnalyzer {
public:
    /// Analyzes the supplied file and produces discovery report.
    /// Returns true on success, false on error.
    bool analyze(const std::string& file_path);

    /// Returns the analysis report as formatted JSON.
    std::string report_json() const;

    /// Returns error message from last analysis.
    const std::string& error_message() const { return error_message_; }

private:
    struct MagicNumber {
        std::uint64_t offset;
        std::string signature;
        std::string description;
    };

    struct StringOccurrence {
        std::uint64_t offset;
        std::string value;
        std::string encoding;  // "ASCII", "UTF-8", "UTF-16LE", "UTF-16BE"
        std::uint64_t length;
    };

    struct ByteSequence {
        std::string hex_bytes;
        std::vector<std::uint64_t> offsets;
        int count;
    };

    struct Section {
        std::uint64_t offset;
        std::uint64_t length;
        std::string description;
    };

    struct AnalyzedSection {
        std::uint64_t offset;
        std::uint64_t length;
        std::string type;              // W2D, XML, PKZIP, WHIP, GZIP, zlib, Binary, Text, Unknown
        double entropy;                // 0.0-8.0, higher = more compressed/random
        std::vector<std::string> keywords_found;  // W2D, WHIP, XML, PKZIP, zlib, GZIP, etc.
        bool likely_compressed;        // Based on entropy and signatures
        std::string classification;    // "Compressed Stream", "XML Manifest", "Drawing Stream", "Unknown"
    };

    // Analysis methods
    void scan_magic_numbers(const std::vector<std::uint8_t>& data);
    void scan_ascii_strings(const std::vector<std::uint8_t>& data);
    void scan_utf8_strings(const std::vector<std::uint8_t>& data);
    void scan_utf16_strings(const std::vector<std::uint8_t>& data);
    void scan_compression_signatures(const std::vector<std::uint8_t>& data);
    void scan_xml_fragments(const std::vector<std::uint8_t>& data);
    void scan_repeated_sequences(const std::vector<std::uint8_t>& data);
    void detect_section_boundaries(const std::vector<std::uint8_t>& data);
    void analyze_sections_detailed(const std::vector<std::uint8_t>& data);

    // Helper methods
    bool is_printable_ascii(uint8_t byte) const;
    bool is_valid_utf8_byte(uint8_t byte, int& continuation_bytes) const;
    std::string bytes_to_hex(const std::vector<std::uint8_t>& bytes, size_t max_bytes = 16) const;
    std::string format_hex_string(const std::string& data) const;
    double calculate_entropy(const std::vector<std::uint8_t>& data, size_t offset, size_t length) const;
    std::vector<std::string> find_keywords_in_section(const std::vector<std::uint8_t>& data, 
                                                       size_t offset, size_t length) const;
    std::string classify_section(const std::vector<std::string>& keywords, double entropy) const;

    // Report data
    std::uint64_t file_size_;
    std::string file_name_;
    std::string file_path_;

    std::vector<MagicNumber> magic_numbers_;
    std::vector<StringOccurrence> strings_;
    std::vector<ByteSequence> repeated_sequences_;
    std::vector<Section> sections_;
    std::vector<AnalyzedSection> analyzed_sections_;  // NEW: Detailed section analysis

    std::string error_message_;
};

}  // namespace dwf_extractor
