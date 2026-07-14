#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace dwf_extractor {

/// Represents a file entry within a DWFx container.
struct DWFxEntry {
    std::string filename;           // Original filename from ZIP
    std::string path;               // Full path in ZIP
    std::uint64_t compressed_size;
    std::uint64_t uncompressed_size;
    std::string compression_method; // "stored" or "deflate"
    std::uint32_t crc32;           // Checksum from ZIP header
    std::uint64_t data_offset;      // Offset of compressed data in file (internal use)
};

/// Handles DWFx (ZIP-based) container operations.
/// Extracts files without interpreting their content.
class DWFxContainer {
public:
    DWFxContainer() = default;
    ~DWFxContainer() = default;

    /// Checks if the supplied file is a DWFx container.
    /// Returns true if file starts with ZIP signature (0x50 0x4B 0x03 0x04).
    static bool is_dwfx(const std::string& file_path);

    /// Opens a DWFx container and enumerates all entries.
    /// Returns true on success, false on error.
    bool open(const std::string& file_path);

    /// Extracts all files to output directory, preserving structure.
    /// Creates output/extracted/ directory.
    /// Returns true on success, false on error.
    bool extract_all(const std::string& output_dir = "output/extracted");

    /// Generates manifest JSON describing all entries.
    /// File written to: output/container_manifest.json
    bool write_manifest(const std::string& output_path = "output/container_manifest.json");

    /// Returns list of all entries found in container.
    const std::vector<DWFxEntry>& entries() const { return entries_; }

    /// Returns total number of files in container.
    size_t entry_count() const { return entries_.size(); }

    /// Returns error message from last operation.
    const std::string& error_message() const { return error_message_; }

private:
    #pragma pack(push, 1)
    struct ZipLocalFileHeader {
        std::uint32_t signature;        // Should be 0x04034b50
        std::uint16_t version;
        std::uint16_t flags;
        std::uint16_t compression;      // 0=stored, 8=deflate
        std::uint16_t mod_time;
        std::uint16_t mod_date;
        std::uint32_t crc32;
        std::uint32_t compressed_size;
        std::uint32_t uncompressed_size;
        std::uint16_t filename_length;
        std::uint16_t extra_length;
        // Followed by: filename (variable), extra field (variable), file data
    };
    #pragma pack(pop)

    // Internal methods
    bool read_zip_entries(const std::vector<std::uint8_t>& file_data);
    bool extract_entry(const std::string& output_dir, const DWFxEntry& entry,
                      const std::vector<std::uint8_t>& file_data, size_t data_offset);
    std::string compression_method_name(std::uint16_t method) const;
    bool decompress_deflate(const std::vector<std::uint8_t>& compressed_data,
                           std::vector<std::uint8_t>& decompressed_data);
    bool create_output_directories(const std::string& file_path) const;

    std::vector<DWFxEntry> entries_;
    std::string file_path_;
    std::string error_message_;
};

}  // namespace dwf_extractor
