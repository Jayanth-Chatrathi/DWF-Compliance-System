#pragma once

#include <string>
#include <vector>
#include <map>
#include <cstdint>
#include <nlohmann/json.hpp>

namespace dwf_extractor {

/// File type classification
enum class FileType {
    XML,
    W2D,
    Image,
    Font,
    Metadata,
    Unknown
};

/// Represents classification results for a single file
struct FileClassification {
    std::string filename;
    std::string full_path;
    FileType type;
    std::string type_name;           // "XML", "W2D", "Image", etc.
    std::uint64_t file_size;
    std::string magic_bytes;         // First 16 bytes as hex string
    std::string xml_root_element;    // For XML files only
    std::string mime_type;           // Detected MIME type if applicable
};

/// Classifies files without interpreting their content.
/// Determines type based on magic bytes and root elements for XML.
class FileClassifier {
public:
    FileClassifier() = default;
    ~FileClassifier() = default;

    /// Scans a directory and classifies all files.
    /// Returns true if scan completes (even if some files fail).
    /// Each file's classification is stored in classifications_.
    bool scan_directory(const std::string& directory_path);

    /// Gets all classifications collected during scan.
    const std::vector<FileClassification>& classifications() const {
        return classifications_;
    }

    /// Gets error message from last operation.
    const std::string& error_message() const { return error_message_; }

    /// Generates manifest JSON from collected classifications.
    /// File written to: output/internal_manifest.json (or specified path)
    bool write_manifest(const std::string& output_path = "output/internal_manifest.json");

private:
    std::vector<FileClassification> classifications_;
    std::string error_message_;

    /// Classifies a single file by reading its content.
    /// Returns true on success, false if file cannot be read.
    FileClassification classify_file(const std::string& file_path);

    /// Reads first N bytes of a file for magic byte analysis.
    std::vector<std::uint8_t> read_file_header(const std::string& file_path, size_t max_bytes = 512);

    /// Detects file type from magic bytes.
    FileType detect_type_from_magic(const std::vector<std::uint8_t>& header);

    /// Extracts XML root element from file content.
    /// Returns empty string if not XML or parsing fails.
    std::string extract_xml_root_element(const std::vector<std::uint8_t>& content);

    /// Converts byte vector to hex string for display.
    std::string bytes_to_hex(const std::vector<std::uint8_t>& bytes, size_t limit = 16);

    /// Converts FileType enum to string.
    std::string file_type_to_string(FileType type);
};

}  // namespace dwf_extractor
