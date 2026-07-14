#pragma once

#include <string>
#include <vector>
#include <optional>
#include <filesystem>
#include <nlohmann/json.hpp>

namespace dwf_extractor {

// File type classification for inventory
enum class InventoryFileType {
    XML,
    W2D,
    Image,
    Font,
    Resource,
    Metadata,
    Unknown
};

// XML metadata extracted from XML files (root element and namespace only)
struct XmlMetadata {
    std::string root_element;
    std::string namespace_uri;
    std::vector<std::string> referenced_resources;  // External files referenced in root element attrs
};

// Individual file inventory entry
struct InventoryEntry {
    size_t index;
    std::string filename;
    std::string path;
    uint64_t file_size;
    InventoryFileType type;
    std::string type_name;
    std::string magic_bytes;              // First 16 bytes as hex
    std::optional<XmlMetadata> xml_data;  // Only populated for XML files
    
    // Convert to JSON
    nlohmann::json to_json() const;
};

// Main inventory scanner class
class XmlInventory {
public:
    XmlInventory();
    ~XmlInventory();

    // Scan directory and classify all files
    bool scan_directory(const std::string& directory_path);

    // Write results to JSON manifest
    bool write_manifest(const std::string& output_path = "output/file_inventory.json");

    // Get all inventory entries
    const std::vector<InventoryEntry>& entries() const { return entries_; }

    // Get error message
    const std::string& error_message() const { return error_message_; }

private:
    std::vector<InventoryEntry> entries_;
    std::string error_message_;

    // Classify a single file
    void classify_file(const std::filesystem::path& file_path, size_t index);

    // Read file header for magic bytes and type detection
    std::vector<std::uint8_t> read_file_header(const std::filesystem::path& file_path, size_t max_bytes = 512);

    // Detect file type from magic bytes and extension
    InventoryFileType detect_type_from_magic(const std::vector<std::uint8_t>& header, const std::string& filename);

    // Extract XML root element, namespace, and referenced resources
    std::optional<XmlMetadata> extract_xml_metadata(const std::filesystem::path& file_path);

    // Extract root element name from XML content
    std::string extract_xml_root_element(const std::vector<std::uint8_t>& header);

    // Extract namespace from root element
    std::string extract_xml_namespace(const std::vector<std::uint8_t>& header);

    // Extract referenced resources from root element
    std::vector<std::string> extract_referenced_resources(const std::vector<std::uint8_t>& header);

    // Convert file type enum to string
    std::string file_type_to_string(InventoryFileType type) const;

    // Convert bytes to hex string
    std::string bytes_to_hex(const std::vector<std::uint8_t>& bytes, size_t limit = 16) const;
};

}  // namespace dwf_extractor
