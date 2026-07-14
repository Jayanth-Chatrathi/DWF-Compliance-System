#include "binary_analyzer.h"
#include "logger.h"

#include <fstream>
#include <sstream>
#include <iomanip>
#include <algorithm>
#include <filesystem>
#include <cctype>
#include <cmath>
#include <cstring>

namespace dwf_extractor {

bool BinaryAnalyzer::analyze(const std::string& file_path)
{
    error_message_.clear();
    file_path_ = file_path;
    file_name_ = std::filesystem::path(file_path).filename().string();

    // Read entire file
    std::ifstream file(file_path, std::ios::binary);
    if (!file) {
        error_message_ = "Failed to open file: " + file_path;
        return false;
    }

    // Get file size
    file.seekg(0, std::ios::end);
    file_size_ = file.tellg();
    file.seekg(0, std::ios::beg);

    std::vector<std::uint8_t> file_data(file_size_);
    file.read(reinterpret_cast<char*>(file_data.data()), file_size_);
    file.close();

    if (file_data.size() != file_size_) {
        error_message_ = "Failed to read complete file";
        return false;
    }

    Logger::instance().info("Binary Analyzer: Starting analysis of " + file_name_);
    std::ostringstream msg;
    msg << "File size: " << file_size_ << " bytes";
    Logger::instance().debug(msg.str());

    // Clear previous results
    magic_numbers_.clear();
    strings_.clear();
    repeated_sequences_.clear();
    sections_.clear();
    analyzed_sections_.clear();

    // Perform analysis passes
    Logger::instance().debug("Binary Analyzer: Scanning for magic numbers");
    scan_magic_numbers(file_data);

    Logger::instance().debug("Binary Analyzer: Scanning for ASCII strings");
    scan_ascii_strings(file_data);

    Logger::instance().debug("Binary Analyzer: Scanning for UTF-8 strings");
    scan_utf8_strings(file_data);

    Logger::instance().debug("Binary Analyzer: Scanning for UTF-16 strings");
    scan_utf16_strings(file_data);

    Logger::instance().debug("Binary Analyzer: Scanning for compression signatures");
    scan_compression_signatures(file_data);

    Logger::instance().debug("Binary Analyzer: Scanning for XML fragments");
    scan_xml_fragments(file_data);

    Logger::instance().debug("Binary Analyzer: Scanning for repeated sequences");
    scan_repeated_sequences(file_data);

    Logger::instance().debug("Binary Analyzer: Detecting section boundaries");
    detect_section_boundaries(file_data);

    Logger::instance().debug("Binary Analyzer: Analyzing section details");
    analyze_sections_detailed(file_data);

    Logger::instance().info("Binary Analyzer: Analysis complete");
    return true;
}

void BinaryAnalyzer::scan_magic_numbers(const std::vector<std::uint8_t>& data)
{
    // Common file signature patterns
    struct MagicPattern {
        std::vector<std::uint8_t> bytes;
        std::string description;
    };

    std::vector<MagicPattern> patterns = {
        { {0x50, 0x4B, 0x03, 0x04}, "ZIP local file header" },
        { {0x50, 0x4B, 0x05, 0x06}, "ZIP end of central directory" },
        { {0x50, 0x4B, 0x07, 0x08}, "ZIP data descriptor" },
        { {0x28, 0x44, 0x57, 0x46}, "DWF text header '(DWF'" },
        { {0x44, 0x57, 0x46}, "DWF binary header 'DWF'" },
        { {0x3C, 0x3F, 0x78, 0x6D, 0x6C}, "XML declaration '<?xml'" },
        { {0x3C, 0x21, 0x44, 0x4F, 0x43, 0x54, 0x59, 0x50, 0x45}, "DOCTYPE" },
        { {0xFF, 0xFE}, "UTF-16LE BOM" },
        { {0xFE, 0xFF}, "UTF-16BE BOM" },
        { {0xEF, 0xBB, 0xBF}, "UTF-8 BOM" },
        { {0x89, 0x50, 0x4E, 0x47}, "PNG signature" },
        { {0xFF, 0xD8, 0xFF}, "JPEG SOI marker" },
        { {0x47, 0x49, 0x46, 0x38}, "GIF header" },
        { {0x25, 0x50, 0x44, 0x46}, "PDF header '%PDF'" },
        { {0x7F, 0x45, 0x4C, 0x46}, "ELF binary" },
        { {0x4D, 0x5A}, "PE executable 'MZ'" },
    };

    // Scan for each pattern
    for (const auto& pattern : patterns) {
        for (size_t offset = 0; offset + pattern.bytes.size() <= data.size(); ++offset) {
            bool match = true;
            for (size_t i = 0; i < pattern.bytes.size(); ++i) {
                if (data[offset + i] != pattern.bytes[i]) {
                    match = false;
                    break;
                }
            }

            if (match) {
                MagicNumber magic;
                magic.offset = offset;
                magic.description = pattern.description;
                for (auto byte : pattern.bytes) {
                    magic.signature += bytes_to_hex({byte}, 1);
                    if (byte != pattern.bytes.back()) magic.signature += " ";
                }
                magic_numbers_.push_back(magic);

                std::ostringstream log;
                log << "Found: " << pattern.description << " at offset 0x" 
                    << std::hex << offset;
                Logger::instance().debug(log.str());
            }
        }
    }
}

void BinaryAnalyzer::scan_ascii_strings(const std::vector<std::uint8_t>& data)
{
    std::string current_string;
    std::uint64_t start_offset = 0;
    const int MIN_STRING_LENGTH = 4;  // Only report strings >= 4 chars

    for (size_t offset = 0; offset < data.size(); ++offset) {
        uint8_t byte = data[offset];

        if (is_printable_ascii(byte) || byte == '\n' || byte == '\t' || byte == '\r') {
            if (current_string.empty()) {
                start_offset = offset;
            }
            current_string += static_cast<char>(byte);
        } else {
            if (current_string.length() >= MIN_STRING_LENGTH) {
                StringOccurrence str;
                str.offset = start_offset;
                str.value = current_string;
                str.encoding = "ASCII";
                str.length = current_string.length();
                strings_.push_back(str);
            }
            current_string.clear();
        }
    }

    if (current_string.length() >= MIN_STRING_LENGTH) {
        StringOccurrence str;
        str.offset = start_offset;
        str.value = current_string;
        str.encoding = "ASCII";
        str.length = current_string.length();
        strings_.push_back(str);
    }
}

void BinaryAnalyzer::scan_utf8_strings(const std::vector<std::uint8_t>& data)
{
    // UTF-8 validation: 1-4 byte sequences
    const int MIN_STRING_LENGTH = 4;
    std::string current_string;
    std::uint64_t start_offset = 0;

    for (size_t offset = 0; offset < data.size(); ++offset) {
        uint8_t byte = data[offset];
        int continuation_bytes = 0;

        // Check for UTF-8 start byte
        bool is_utf8_start = false;
        if (byte <= 0x7F) {
            is_utf8_start = (byte >= 0x20 && byte <= 0x7E) || byte == '\n' || byte == '\t' || byte == '\r';
        } else if ((byte & 0xE0) == 0xC0) {
            is_utf8_start = true;
            continuation_bytes = 1;
        } else if ((byte & 0xF0) == 0xE0) {
            is_utf8_start = true;
            continuation_bytes = 2;
        } else if ((byte & 0xF8) == 0xF0) {
            is_utf8_start = true;
            continuation_bytes = 3;
        }

        if (is_utf8_start) {
            if (current_string.empty()) {
                start_offset = offset;
            }
            current_string += static_cast<char>(byte);

            // Verify continuation bytes
            bool valid = true;
            for (int i = 0; i < continuation_bytes && offset + i + 1 < data.size(); ++i) {
                uint8_t next_byte = data[offset + i + 1];
                if ((next_byte & 0xC0) != 0x80) {
                    valid = false;
                    break;
                }
                current_string += static_cast<char>(next_byte);
                offset++;
            }

            if (!valid) {
                current_string.clear();
            }
        } else {
            if (current_string.length() >= MIN_STRING_LENGTH) {
                StringOccurrence str;
                str.offset = start_offset;
                str.value = current_string;
                str.encoding = "UTF-8";
                str.length = current_string.length();
                strings_.push_back(str);
            }
            current_string.clear();
        }
    }

    if (current_string.length() >= MIN_STRING_LENGTH) {
        StringOccurrence str;
        str.offset = start_offset;
        str.value = current_string;
        str.encoding = "UTF-8";
        str.length = current_string.length();
        strings_.push_back(str);
    }
}

void BinaryAnalyzer::scan_utf16_strings(const std::vector<std::uint8_t>& data)
{
    // Scan for UTF-16LE strings (null-terminated wide chars)
    const int MIN_STRING_LENGTH = 4;
    const size_t STEP = 2;  // UTF-16 is 2 bytes per char

    // UTF-16LE
    if (data.size() >= STEP) {
        std::string current_string;
        std::uint64_t start_offset = 0;

        for (size_t offset = 0; offset + STEP <= data.size(); offset += STEP) {
            uint8_t low = data[offset];
            uint8_t high = data[offset + 1];
            uint16_t char_code = low | (high << 8);

            if ((char_code >= 0x20 && char_code <= 0x7E) || char_code == '\n' || char_code == '\t') {
                if (current_string.empty()) {
                    start_offset = offset;
                }
                current_string += static_cast<char>(low);
            } else if (char_code == 0x0000) {
                if (current_string.length() >= MIN_STRING_LENGTH) {
                    StringOccurrence str;
                    str.offset = start_offset;
                    str.value = current_string;
                    str.encoding = "UTF-16LE";
                    str.length = current_string.length();
                    strings_.push_back(str);
                }
                current_string.clear();
            } else {
                current_string.clear();
            }
        }
    }
}

void BinaryAnalyzer::scan_compression_signatures(const std::vector<std::uint8_t>& data)
{
    struct CompressionSignature {
        std::vector<std::uint8_t> bytes;
        std::string name;
    };

    std::vector<CompressionSignature> signatures = {
        { {0x1F, 0x8B, 0x08}, "GZIP" },
        { {0x78, 0x9C}, "DEFLATE" },
        { {0x78, 0xDA}, "DEFLATE (max compression)" },
        { {0x42, 0x5A, 0x68}, "BZIP2" },
        { {0x37, 0x7A, 0xBC, 0xAF, 0x27, 0x1C}, "7-Zip" },
        { {0xFD, 0x37, 0x7A, 0x58, 0x5A, 0x00}, "XZ" },
    };

    for (const auto& sig : signatures) {
        for (size_t offset = 0; offset + sig.bytes.size() <= data.size(); ++offset) {
            bool match = true;
            for (size_t i = 0; i < sig.bytes.size(); ++i) {
                if (data[offset + i] != sig.bytes[i]) {
                    match = false;
                    break;
                }
            }

            if (match) {
                std::ostringstream log;
                log << "Found " << sig.name << " signature at offset 0x" 
                    << std::hex << offset;
                Logger::instance().debug(log.str());
                // Note: We could track these, but just reporting for now
            }
        }
    }
}

void BinaryAnalyzer::scan_xml_fragments(const std::vector<std::uint8_t>& data)
{
    // Look for XML tag patterns: <...>
    for (size_t offset = 0; offset < data.size(); ++offset) {
        if (data[offset] == '<') {
            std::string xml_fragment;
            xml_fragment += '<';
            size_t pos = offset + 1;

            // Collect until closing '>' (with reasonable limit)
            while (pos < data.size() && pos < offset + 256) {
                uint8_t byte = data[pos];
                if (byte >= 0x20 && byte <= 0x7E) {
                    xml_fragment += static_cast<char>(byte);
                    if (byte == '>') {
                        // Found complete tag
                        StringOccurrence str;
                        str.offset = offset;
                        str.value = xml_fragment;
                        str.encoding = "XML";
                        str.length = xml_fragment.length();
                        strings_.push_back(str);
                        break;
                    }
                } else if (byte == '\n' || byte == '\r' || byte == '\t') {
                    xml_fragment += static_cast<char>(byte);
                } else {
                    break;  // Invalid XML character
                }
                pos++;
            }
        }
    }
}

void BinaryAnalyzer::scan_repeated_sequences(const std::vector<std::uint8_t>& data)
{
    // Look for repeated 4-byte sequences
    std::map<std::string, std::vector<std::uint64_t>> sequence_offsets;
    const size_t SEQUENCE_LENGTH = 4;

    if (data.size() < SEQUENCE_LENGTH) return;

    for (size_t offset = 0; offset + SEQUENCE_LENGTH <= data.size(); ++offset) {
        std::string hex_seq = bytes_to_hex(
            std::vector<std::uint8_t>(data.begin() + offset, data.begin() + offset + SEQUENCE_LENGTH), 
            SEQUENCE_LENGTH
        );
        sequence_offsets[hex_seq].push_back(offset);
    }

    // Report sequences that appear multiple times
    for (const auto& [hex_seq, offsets] : sequence_offsets) {
        if (offsets.size() >= 3) {  // Only report if appears 3+ times
            ByteSequence seq;
            seq.hex_bytes = hex_seq;
            seq.offsets = offsets;
            seq.count = offsets.size();
            repeated_sequences_.push_back(seq);
        }
    }

    // Sort by count descending
    std::sort(repeated_sequences_.begin(), repeated_sequences_.end(),
        [](const ByteSequence& a, const ByteSequence& b) {
            return a.count > b.count;
        }
    );

    // Keep top 50
    if (repeated_sequences_.size() > 50) {
        repeated_sequences_.resize(50);
    }
}

void BinaryAnalyzer::detect_section_boundaries(const std::vector<std::uint8_t>& data)
{
    // Look for large blocks of different content types
    // This is a heuristic approach - look for transitions in byte patterns

    const size_t BLOCK_SIZE = 4096;
    if (data.size() < BLOCK_SIZE) return;

    // Analyze entropy/patterns in blocks
    for (size_t offset = 0; offset < data.size(); offset += BLOCK_SIZE) {
        size_t block_end = std::min(offset + BLOCK_SIZE, data.size());
        
        // Check if this block contains mostly binary vs. text
        int binary_count = 0;
        int text_count = 0;
        
        for (size_t i = offset; i < block_end; ++i) {
            uint8_t byte = data[i];
            if ((byte < 0x20 && byte != '\n' && byte != '\r' && byte != '\t') || byte > 0x7E) {
                binary_count++;
            } else {
                text_count++;
            }
        }

        std::string description;
        if (text_count > binary_count * 2) {
            description = "Text block";
        } else if (binary_count > text_count * 2) {
            description = "Binary block";
        } else {
            description = "Mixed content";
        }

        Section section;
        section.offset = offset;
        section.length = block_end - offset;
        section.description = description;
        sections_.push_back(section);
    }
}

bool BinaryAnalyzer::is_printable_ascii(uint8_t byte) const
{
    return (byte >= 0x20 && byte <= 0x7E);
}

bool BinaryAnalyzer::is_valid_utf8_byte(uint8_t byte, int& continuation_bytes) const
{
    if (byte <= 0x7F) {
        continuation_bytes = 0;
        return true;
    } else if ((byte & 0xE0) == 0xC0) {
        continuation_bytes = 1;
        return true;
    } else if ((byte & 0xF0) == 0xE0) {
        continuation_bytes = 2;
        return true;
    } else if ((byte & 0xF8) == 0xF0) {
        continuation_bytes = 3;
        return true;
    }
    return false;
}

std::string BinaryAnalyzer::bytes_to_hex(const std::vector<std::uint8_t>& bytes, size_t max_bytes) const
{
    std::ostringstream oss;
    size_t limit = std::min(bytes.size(), max_bytes);
    for (size_t i = 0; i < limit; ++i) {
        if (i > 0) oss << " ";
        oss << std::hex << std::setw(2) << std::setfill('0') 
            << static_cast<int>(bytes[i]);
    }
    return oss.str();
}

std::string BinaryAnalyzer::report_json() const
{
    std::ostringstream json;
    json << std::fixed << std::setprecision(2);

    json << "{\n";
    json << "  \"file_metadata\": {\n";
    json << "    \"name\": \"" << file_name_ << "\",\n";
    json << "    \"path\": \"" << file_path_ << "\",\n";
    json << "    \"size_bytes\": " << file_size_ << "\n";
    json << "  },\n";

    // Magic numbers
    json << "  \"magic_numbers\": [\n";
    for (size_t i = 0; i < magic_numbers_.size(); ++i) {
        const auto& magic = magic_numbers_[i];
        json << "    {\n";
        json << "      \"offset\": \"0x" << std::hex << magic.offset << std::dec << "\",\n";
        json << "      \"bytes\": \"" << magic.signature << "\",\n";
        json << "      \"description\": \"" << magic.description << "\"\n";
        json << "    }";
        if (i < magic_numbers_.size() - 1) json << ",";
        json << "\n";
    }
    json << "  ],\n";

    // Strings found
    json << "  \"strings\": {\n";
    json << "    \"total_count\": " << strings_.size() << ",\n";
    json << "    \"by_encoding\": {\n";

    // Count by encoding
    std::map<std::string, int> encoding_counts;
    for (const auto& str : strings_) {
        encoding_counts[str.encoding]++;
    }

    bool first_encoding = true;
    for (const auto& [encoding, count] : encoding_counts) {
        if (!first_encoding) json << ",\n";
        json << "      \"" << encoding << "\": " << count;
        first_encoding = false;
    }
    json << "\n";
    json << "    },\n";
    json << "    \"samples\": [\n";

    // Show first 20 strings
    int string_count = 0;
    for (const auto& str : strings_) {
        if (string_count >= 20) break;

        json << "      {\n";
        json << "        \"offset\": \"0x" << std::hex << str.offset << std::dec << "\",\n";
        json << "        \"encoding\": \"" << str.encoding << "\",\n";
        json << "        \"length\": " << str.length << ",\n";

        // Escape JSON string
        std::string escaped = str.value;
        // Basic escaping
        size_t pos = 0;
        while ((pos = escaped.find('"', pos)) != std::string::npos) {
            escaped.replace(pos, 1, "\\\"");
            pos += 2;
        }
        pos = 0;
        while ((pos = escaped.find('\\', pos)) != std::string::npos) {
            if (pos + 1 < escaped.size() && escaped[pos + 1] != '"') {
                escaped.replace(pos, 1, "\\\\");
                pos += 2;
            } else {
                pos++;
            }
        }
        pos = 0;
        while ((pos = escaped.find('\n', pos)) != std::string::npos) {
            escaped.replace(pos, 1, "\\n");
            pos += 2;
        }

        json << "        \"value\": \"" << escaped << "\"\n";
        json << "      }";
        if (string_count < std::min(20, static_cast<int>(strings_.size()) - 1)) {
            json << ",";
        }
        json << "\n";
        string_count++;
    }
    json << "    ]\n";
    json << "  },\n";

    // Repeated sequences
    json << "  \"repeated_byte_sequences\": {\n";
    json << "    \"total_unique\": " << repeated_sequences_.size() << ",\n";
    json << "    \"samples\": [\n";

    for (size_t i = 0; i < std::min(size_t(20), repeated_sequences_.size()); ++i) {
        const auto& seq = repeated_sequences_[i];
        json << "      {\n";
        json << "        \"bytes\": \"" << seq.hex_bytes << "\",\n";
        json << "        \"occurrence_count\": " << seq.count << ",\n";
        json << "        \"offsets_first_10\": [";

        for (size_t j = 0; j < std::min(size_t(10), seq.offsets.size()); ++j) {
            if (j > 0) json << ", ";
            json << "\"0x" << std::hex << seq.offsets[j] << std::dec << "\"";
        }
        json << "]\n";
        json << "      }";
        if (i < std::min(size_t(20), repeated_sequences_.size()) - 1) {
            json << ",";
        }
        json << "\n";
    }
    json << "    ]\n";
    json << "  },\n";

    // Sections
    json << "  \"sections\": {\n";
    json << "    \"total_blocks\": " << sections_.size() << ",\n";
    json << "    \"samples\": [\n";

    for (size_t i = 0; i < std::min(size_t(50), sections_.size()); ++i) {
        const auto& sec = sections_[i];
        json << "      {\n";
        json << "        \"offset\": \"0x" << std::hex << sec.offset << std::dec << "\",\n";
        json << "        \"length\": " << sec.length << ",\n";
        json << "        \"description\": \"" << sec.description << "\"\n";
        json << "      }";
        if (i < std::min(size_t(50), sections_.size()) - 1) {
            json << ",";
        }
        json << "\n";
    }
    json << "    ]\n";
    json << "  },\n";

    // Analyzed Sections (NEW)
    json << "  \"analyzed_sections\": {\n";
    json << "    \"total_sections\": " << analyzed_sections_.size() << ",\n";
    json << "    \"sections\": [\n";

    for (size_t i = 0; i < analyzed_sections_.size(); ++i) {
        const auto& sec = analyzed_sections_[i];
        json << "      {\n";
        json << "        \"offset\": \"0x" << std::hex << sec.offset << std::dec << "\",\n";
        json << "        \"size\": " << sec.length << ",\n";
        json << "        \"type\": \"" << sec.type << "\",\n";
        json << "        \"entropy\": " << std::fixed << std::setprecision(2) << sec.entropy << ",\n";
        json << "        \"likely_compressed\": " << (sec.likely_compressed ? "true" : "false") << ",\n";
        json << "        \"classification\": \"" << sec.classification << "\",\n";
        json << "        \"keywords_found\": [";
        for (size_t j = 0; j < sec.keywords_found.size(); ++j) {
            if (j > 0) json << ", ";
            json << "\"" << sec.keywords_found[j] << "\"";
        }
        json << "]\n";
        json << "      }";
        if (i < analyzed_sections_.size() - 1) {
            json << ",";
        }
        json << "\n";
    }
    json << "    ]\n";
    json << "  }\n";

    json << "}\n";

    return json.str();
}

double BinaryAnalyzer::calculate_entropy(const std::vector<std::uint8_t>& data, 
                                         size_t offset, size_t length) const
{
    if (offset >= data.size() || length == 0) {
        return 0.0;
    }

    size_t actual_length = std::min(length, data.size() - offset);
    if (actual_length == 0) return 0.0;

    // Count byte frequencies
    std::vector<int> freq(256, 0);
    for (size_t i = offset; i < offset + actual_length; ++i) {
        freq[data[i]]++;
    }

    // Calculate Shannon entropy
    double entropy = 0.0;
    for (int f : freq) {
        if (f > 0) {
            double p = static_cast<double>(f) / actual_length;
            entropy -= p * std::log2(p);
        }
    }

    return entropy;
}

std::vector<std::string> BinaryAnalyzer::find_keywords_in_section(const std::vector<std::uint8_t>& data,
                                                                   size_t offset, size_t length) const
{
    std::vector<std::string> keywords;

    if (offset >= data.size() || length == 0) {
        return keywords;
    }

    size_t actual_length = std::min(length, data.size() - offset);
    size_t end = offset + actual_length;

    // Search for keyword signatures
    const std::vector<std::pair<std::string, std::vector<uint8_t>>> patterns = {
        { "W2D", {0x57, 0x32, 0x44} },                    // "W2D"
        { "WHIP", {0x57, 0x48, 0x49, 0x50} },             // "WHIP"
        { "XML", {0x58, 0x4D, 0x4C} },                    // "XML"
        { "PKZIP", {0x50, 0x4B, 0x03, 0x04} },            // PK\x03\x04
        { "zlib", {0x78, 0x9C} },                         // zlib header (common)
        { "GZIP", {0x1F, 0x8B, 0x08} }                    // GZIP header
    };

    for (const auto& [keyword, pattern] : patterns) {
        for (size_t i = offset; i + pattern.size() <= end; ++i) {
            bool match = std::equal(pattern.begin(), pattern.end(), data.begin() + i);
            if (match) {
                // Check if we haven't already added this keyword
                if (std::find(keywords.begin(), keywords.end(), keyword) == keywords.end()) {
                    keywords.push_back(keyword);
                }
            }
        }
    }

    return keywords;
}

std::string BinaryAnalyzer::classify_section(const std::vector<std::string>& keywords, 
                                              double entropy) const
{
    // Classification rules
    bool has_compression = false;
    bool has_xml = false;
    bool has_drawing = false;

    for (const auto& kw : keywords) {
        if (kw == "zlib" || kw == "GZIP" || kw == "PKZIP") {
            has_compression = true;
        }
        if (kw == "XML") {
            has_xml = true;
        }
        if (kw == "W2D" || kw == "WHIP") {
            has_drawing = true;
        }
    }

    // High entropy (7.0+) typically indicates compression
    if (entropy >= 7.0) {
        has_compression = true;
    }

    if (has_compression) {
        return "Compressed Stream";
    }
    if (has_xml) {
        return "XML Manifest";
    }
    if (has_drawing) {
        return "Drawing Stream";
    }

    return "Unknown";
}

void BinaryAnalyzer::analyze_sections_detailed(const std::vector<std::uint8_t>& data)
{
    // Analyze each detected section
    const size_t SECTION_SIZE = 262144;  // 256 KB sections for analysis
    
    for (size_t offset = 0; offset < data.size(); offset += SECTION_SIZE) {
        size_t section_length = std::min(SECTION_SIZE, data.size() - offset);
        
        // Calculate entropy
        double entropy = calculate_entropy(data, offset, section_length);
        
        // Find keywords
        auto keywords = find_keywords_in_section(data, offset, section_length);
        
        // Classify section
        std::string classification = classify_section(keywords, entropy);
        
        // Determine type
        std::string section_type = "Unknown";
        if (!keywords.empty()) {
            section_type = keywords[0];
        }
        if (entropy >= 7.0 && section_type == "Unknown") {
            section_type = "Compressed";
        }
        if (entropy < 2.0 && section_type == "Unknown") {
            section_type = "Text/Metadata";
        }
        
        // Create analyzed section entry
        AnalyzedSection sec;
        sec.offset = offset;
        sec.length = section_length;
        sec.type = section_type;
        sec.entropy = entropy;
        sec.keywords_found = keywords;
        sec.likely_compressed = entropy >= 6.5;
        sec.classification = classification;
        
        analyzed_sections_.push_back(sec);
    }

    std::ostringstream msg;
    msg << "Analyzed " << analyzed_sections_.size() << " sections for keywords and entropy";
    Logger::instance().debug(msg.str());
}

}  // namespace dwf_extractor
