#include "dwfx_container.h"
#include "logger.h"

#include <fstream>
#include <iostream>
#include <sstream>
#include <iomanip>
#include <algorithm>
#include <filesystem>
#include <cstring>
#include <zlib.h>

namespace dwf_extractor {

bool DWFxContainer::is_dwfx(const std::string& file_path)
{
    // DWFx files have "(DWF" text header followed by ZIP content
    std::ifstream file(file_path, std::ios::binary);
    if (!file.is_open()) {
        return false;
    }

    // Read first 256 bytes to check for DWF header and ZIP signature
    std::vector<std::uint8_t> header(256);
    file.read(reinterpret_cast<char*>(header.data()), 256);
    std::streamsize bytes_read = file.gcount();
    file.close();

    // Check for "(DWF" text header at offset 0
    if (bytes_read >= 4) {
        if (header[0] == '(' && header[1] == 'D' && header[2] == 'W' && header[3] == 'F') {
            // Found DWF header, now look for ZIP signature within first 256 bytes
            const std::uint32_t ZIP_SIGNATURE = 0x04034b50;
            for (size_t i = 0; i + 4 <= (size_t)bytes_read; ++i) {
                std::uint32_t sig;
                std::memcpy(&sig, header.data() + i, sizeof(sig));
                if (sig == ZIP_SIGNATURE) {
                    return true;
                }
            }
        }
    }

    // Fallback: check if file starts with ZIP signature (non-DWFx ZIP)
    if (bytes_read >= 4) {
        const std::uint32_t ZIP_SIGNATURE = 0x04034b50;
        std::uint32_t signature;
        std::memcpy(&signature, header.data(), sizeof(signature));
        if (signature == ZIP_SIGNATURE) {
            return true;
        }
    }
    
    return false;
}

bool DWFxContainer::open(const std::string& file_path)
{
    error_message_.clear();
    entries_.clear();
    file_path_ = file_path;

    // Verify it's a ZIP file
    if (!is_dwfx(file_path)) {
        error_message_ = "File does not have ZIP signature (not a DWFx container)";
        Logger::instance().warning("DWFxContainer: " + error_message_);
        return false;
    }

    // Read entire file
    std::ifstream file(file_path, std::ios::binary | std::ios::ate);
    if (!file.is_open()) {
        error_message_ = "Failed to open file: " + file_path;
        Logger::instance().error("DWFxContainer: " + error_message_);
        return false;
    }

    std::streamsize file_size = file.tellg();
    file.seekg(0, std::ios::beg);

    std::vector<std::uint8_t> file_data(file_size);
    if (!file.read(reinterpret_cast<char*>(file_data.data()), file_size)) {
        error_message_ = "Failed to read file data";
        Logger::instance().error("DWFxContainer: " + error_message_);
        return false;
    }
    file.close();

    // Parse ZIP entries
    if (!read_zip_entries(file_data)) {
        return false;
    }

    std::ostringstream msg;
    msg << "DWFxContainer: Opened " << file_path << " with " << entries_.size() << " entries";
    Logger::instance().info(msg.str());

    return true;
}

bool DWFxContainer::read_zip_entries(const std::vector<std::uint8_t>& file_data)
{
    const std::uint32_t ZIP_SIGNATURE = 0x04034b50;
    
    // Find the start of ZIP data
    size_t offset = 0;
    bool found_zip_start = false;
    
    for (size_t i = 0; i + 4 <= file_data.size(); ++i) {
        std::uint32_t signature;
        std::memcpy(&signature, file_data.data() + i, sizeof(signature));
        if (signature == ZIP_SIGNATURE) {
            offset = i;
            found_zip_start = true;
            break;
        }
    }
    
    if (!found_zip_start) {
        error_message_ = "No ZIP local file headers found in file";
        Logger::instance().warning("DWFxContainer: " + error_message_);
        return false;
    }

    int entry_count = 0;
    while (offset + sizeof(ZipLocalFileHeader) <= file_data.size()) {
        // Read local file header
        if (offset + 4 > file_data.size()) break;

        std::uint32_t signature;
        std::memcpy(&signature, file_data.data() + offset, sizeof(signature));

        // Stop when we hit central directory or end of file
        if (signature != ZIP_SIGNATURE) {
            break;
        }

        if (offset + sizeof(ZipLocalFileHeader) > file_data.size()) {
            break;
        }

        ZipLocalFileHeader header;
        std::memcpy(&header, file_data.data() + offset, sizeof(header));
        offset += sizeof(ZipLocalFileHeader);

        // Read filename
        if (offset + header.filename_length > file_data.size()) {
            error_message_ = "Invalid ZIP: filename extends beyond file";
            return false;
        }

        std::string filename(reinterpret_cast<const char*>(file_data.data() + offset),
                            header.filename_length);
        offset += header.filename_length;

        // Skip extra field
        if (offset + header.extra_length > file_data.size()) {
            error_message_ = "Invalid ZIP: extra field extends beyond file";
            return false;
        }
        offset += header.extra_length;

        // Verify we have file data
        if (offset + header.compressed_size > file_data.size()) {
            error_message_ = "Invalid ZIP: file data extends beyond file";
            return false;
        }

        // Create entry
        DWFxEntry entry;
        entry.filename = filename;
        entry.path = filename;
        entry.compressed_size = header.compressed_size;
        entry.uncompressed_size = header.uncompressed_size;
        entry.compression_method = compression_method_name(header.compression);
        entry.crc32 = header.crc32;
        entry.data_offset = offset;  // Store offset to compressed data

        entries_.push_back(entry);
        entry_count++;

        // Skip to next entry
        offset += header.compressed_size;
    }

    if (entries_.empty()) {
        error_message_ = "No ZIP entries found in file";
        Logger::instance().warning("DWFxContainer: " + error_message_);
        return false;
    }

    return true;
}

std::string DWFxContainer::compression_method_name(std::uint16_t method) const
{
    switch (method) {
        case 0: return "stored";
        case 8: return "deflate";
        default: return "unknown";
    }
}

bool DWFxContainer::extract_all(const std::string& output_dir)
{
    error_message_.clear();

    // Create output directory
    try {
        std::filesystem::create_directories(output_dir);
    } catch (const std::exception& e) {
        error_message_ = std::string("Failed to create output directory: ") + e.what();
        Logger::instance().error("DWFxContainer: " + error_message_);
        return false;
    }

    // Read file data once for extraction
    std::ifstream file(file_path_, std::ios::binary | std::ios::ate);
    if (!file.is_open()) {
        error_message_ = "Failed to open file for extraction: " + file_path_;
        Logger::instance().error("DWFxContainer: " + error_message_);
        return false;
    }

    std::streamsize file_size = file.tellg();
    file.seekg(0, std::ios::beg);

    std::vector<std::uint8_t> file_data(file_size);
    if (!file.read(reinterpret_cast<char*>(file_data.data()), file_size)) {
        error_message_ = "Failed to read file data for extraction";
        Logger::instance().error("DWFxContainer: " + error_message_);
        return false;
    }
    file.close();

    // Extract each entry using pre-computed offset
    for (const auto& entry : entries_) {
        // Verify offset is valid
        if (entry.data_offset >= (std::uint64_t)file_data.size() ||
            entry.data_offset + entry.compressed_size > (std::uint64_t)file_data.size()) {
            error_message_ = "Invalid entry offset: " + entry.filename;
            Logger::instance().warning("DWFxContainer: " + error_message_);
            continue;  // Skip this entry
        }

        if (!extract_entry(output_dir, entry, file_data, entry.data_offset)) {
            Logger::instance().warning("DWFxContainer: Failed to extract " + entry.filename);
            continue;  // Continue with next entry
        }
    }

    std::ostringstream msg;
    msg << "DWFxContainer: Extracted " << entries_.size() << " files to " << output_dir;
    Logger::instance().info(msg.str());

    return true;
}

bool DWFxContainer::extract_entry(const std::string& output_dir, const DWFxEntry& entry,
                                  const std::vector<std::uint8_t>& file_data, size_t data_offset)
{
    // Create subdirectories
    std::filesystem::path output_path = std::filesystem::path(output_dir) / entry.path;
    try {
        std::filesystem::create_directories(output_path.parent_path());
    } catch (const std::exception& e) {
        error_message_ = std::string("Failed to create directory: ") + e.what();
        Logger::instance().warning("DWFxContainer: " + error_message_);
        return false;
    }

    // Extract/decompress file
    std::vector<std::uint8_t> file_contents;

    if (entry.compression_method == "stored") {
        // File is stored uncompressed
        if (data_offset + entry.compressed_size > file_data.size()) {
            error_message_ = "Invalid offset for stored file: " + entry.filename;
            Logger::instance().warning("DWFxContainer: " + error_message_);
            return false;
        }
        file_contents.insert(file_contents.end(),
                            file_data.begin() + data_offset,
                            file_data.begin() + data_offset + entry.compressed_size);
    } else if (entry.compression_method == "deflate") {
        // File is deflate compressed
        if (data_offset + entry.compressed_size > file_data.size()) {
            error_message_ = "Invalid offset for deflate file: " + entry.filename;
            Logger::instance().warning("DWFxContainer: " + error_message_);
            return false;
        }

        std::vector<std::uint8_t> compressed_data(
            file_data.begin() + data_offset,
            file_data.begin() + data_offset + entry.compressed_size);

        if (!decompress_deflate(compressed_data, file_contents)) {
            return false;
        }

        if (file_contents.size() != entry.uncompressed_size) {
            std::ostringstream msg;
            msg << "Warning: Decompressed size mismatch for " << entry.filename
                << ": expected " << entry.uncompressed_size
                << ", got " << file_contents.size();
            Logger::instance().warning("DWFxContainer: " + msg.str());
        }
    } else {
        error_message_ = "Unsupported compression method: " + entry.compression_method;
        Logger::instance().warning("DWFxContainer: " + error_message_);
        return false;
    }

    // Write to output file
    std::ofstream out_file(output_path, std::ios::binary);
    if (!out_file.is_open()) {
        error_message_ = "Failed to create output file: " + output_path.string();
        Logger::instance().warning("DWFxContainer: " + error_message_);
        return false;
    }

    out_file.write(reinterpret_cast<const char*>(file_contents.data()), file_contents.size());
    out_file.close();

    return true;
}

bool DWFxContainer::decompress_deflate(const std::vector<std::uint8_t>& compressed_data,
                                       std::vector<std::uint8_t>& decompressed_data)
{
    // Allocate output buffer (start with expected size, resize if needed)
    decompressed_data.clear();
    decompressed_data.resize(compressed_data.size() * 4);  // Initial estimate

    z_stream stream;
    stream.zalloc = Z_NULL;
    stream.zfree = Z_NULL;
    stream.opaque = Z_NULL;

    // Initialize decompression (negative window bits for raw deflate)
    if (inflateInit2(&stream, -MAX_WBITS) != Z_OK) {
        error_message_ = "Failed to initialize zlib decompression";
        Logger::instance().warning("DWFxContainer: " + error_message_);
        return false;
    }

    stream.avail_in = static_cast<unsigned int>(compressed_data.size());
    stream.next_in = const_cast<unsigned char*>(compressed_data.data());

    int result;
    size_t total_out = 0;

    do {
        stream.avail_out = static_cast<unsigned int>(decompressed_data.size() - total_out);
        stream.next_out = decompressed_data.data() + total_out;

        result = inflate(&stream, Z_NO_FLUSH);

        total_out += stream.total_out - total_out;

        if (result == Z_BUF_ERROR) {
            // Output buffer too small, resize and continue
            decompressed_data.resize(decompressed_data.size() * 2);
            stream.next_out = decompressed_data.data() + total_out;
            stream.avail_out = static_cast<unsigned int>(decompressed_data.size() - total_out);
            result = inflate(&stream, Z_NO_FLUSH);
        }

        if (result != Z_OK && result != Z_STREAM_END) {
            error_message_ = std::string("Decompression error: ") + stream.msg;
            Logger::instance().warning("DWFxContainer: " + error_message_);
            inflateEnd(&stream);
            return false;
        }
    } while (result != Z_STREAM_END);

    inflateEnd(&stream);

    // Trim to actual size
    decompressed_data.resize(stream.total_out);

    return true;
}

bool DWFxContainer::write_manifest(const std::string& output_path)
{
    std::ofstream manifest(output_path);
    if (!manifest.is_open()) {
        error_message_ = "Failed to create manifest file: " + output_path;
        Logger::instance().error("DWFxContainer: " + error_message_);
        return false;
    }

    manifest << "{\n";
    manifest << "  \"container_type\": \"DWFx\",\n";
    manifest << "  \"file_path\": \"" << file_path_ << "\",\n";
    manifest << "  \"total_entries\": " << entries_.size() << ",\n";
    manifest << "  \"entries\": [\n";

    for (size_t i = 0; i < entries_.size(); ++i) {
        const auto& entry = entries_[i];

        manifest << "    {\n";
        manifest << "      \"index\": " << i << ",\n";
        manifest << "      \"filename\": \"" << entry.filename << "\",\n";
        manifest << "      \"path\": \"" << entry.path << "\",\n";
        manifest << "      \"compressed_size\": " << entry.compressed_size << ",\n";
        manifest << "      \"uncompressed_size\": " << entry.uncompressed_size << ",\n";
        manifest << "      \"compression_method\": \"" << entry.compression_method << "\",\n";
        manifest << "      \"compression_ratio\": "
                 << std::fixed << std::setprecision(2)
                 << (entry.uncompressed_size > 0 ?
                     (100.0 * entry.compressed_size / entry.uncompressed_size) : 0.0)
                 << ",\n";
        manifest << "      \"crc32\": \"0x" << std::hex << std::setfill('0') << std::setw(8)
                 << entry.crc32 << std::dec << "\"\n";
        manifest << "    }";
        if (i < entries_.size() - 1) {
            manifest << ",";
        }
        manifest << "\n";
    }

    manifest << "  ],\n";
    manifest << "  \"summary\": {\n";

    // Calculate statistics
    std::uint64_t total_compressed = 0;
    std::uint64_t total_uncompressed = 0;
    int deflate_count = 0;
    int stored_count = 0;

    for (const auto& entry : entries_) {
        total_compressed += entry.compressed_size;
        total_uncompressed += entry.uncompressed_size;
        if (entry.compression_method == "deflate") {
            deflate_count++;
        } else if (entry.compression_method == "stored") {
            stored_count++;
        }
    }

    manifest << "    \"total_compressed_bytes\": " << total_compressed << ",\n";
    manifest << "    \"total_uncompressed_bytes\": " << total_uncompressed << ",\n";
    manifest << "    \"overall_compression_ratio\": "
             << std::fixed << std::setprecision(2)
             << (total_uncompressed > 0 ?
                 (100.0 * total_compressed / total_uncompressed) : 0.0)
             << ",\n";
    manifest << "    \"deflate_count\": " << deflate_count << ",\n";
    manifest << "    \"stored_count\": " << stored_count << "\n";
    manifest << "  }\n";
    manifest << "}\n";

    manifest.close();

    std::ostringstream msg;
    msg << "DWFxContainer: Manifest written to " << output_path;
    Logger::instance().info(msg.str());

    return true;
}

}  // namespace dwf_extractor
