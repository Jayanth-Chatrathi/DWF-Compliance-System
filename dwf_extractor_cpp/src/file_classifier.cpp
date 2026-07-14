#include "file_classifier.h"
#include "logger.h"

#include <filesystem>
#include <fstream>
#include <sstream>
#include <iomanip>
#include <algorithm>
#include <cctype>
#include <regex>

namespace dwf_extractor {

bool FileClassifier::scan_directory(const std::string& directory_path)
{
    error_message_.clear();
    classifications_.clear();

    try {
        if (!std::filesystem::exists(directory_path)) {
            error_message_ = "Directory does not exist: " + directory_path;
            Logger::instance().error("FileClassifier: " + error_message_);
            return false;
        }

        // Recursively scan all files
        for (const auto& entry : std::filesystem::recursive_directory_iterator(directory_path)) {
            if (entry.is_regular_file()) {
                FileClassification classification = classify_file(entry.path().string());
                classifications_.push_back(classification);
            }
        }

        std::ostringstream msg;
        msg << "FileClassifier: Classified " << classifications_.size() << " files from " << directory_path;
        Logger::instance().info(msg.str());

        return true;
    } catch (const std::exception& e) {
        error_message_ = std::string("Failed to scan directory: ") + e.what();
        Logger::instance().error("FileClassifier: " + error_message_);
        return false;
    }
}

FileClassification FileClassifier::classify_file(const std::string& file_path)
{
    FileClassification result;
    result.filename = std::filesystem::path(file_path).filename().string();
    result.full_path = file_path;
    result.type = FileType::Unknown;
    result.type_name = "Unknown";
    result.xml_root_element = "";
    result.mime_type = "";

    try {
        result.file_size = std::filesystem::file_size(file_path);

        // Read file header for magic byte analysis
        auto header = read_file_header(file_path, 512);
        result.magic_bytes = bytes_to_hex(header, 16);

        if (header.empty()) {
            return result;  // Empty file
        }

        // Detect type from magic bytes
        result.type = detect_type_from_magic(header);
        result.type_name = file_type_to_string(result.type);

        // Check by file extension as fallback or supplementary metadata
        std::string filename_lower = result.filename;
        std::transform(filename_lower.begin(), filename_lower.end(), filename_lower.begin(), ::tolower);

        if (result.type == FileType::Unknown) {
            if (filename_lower.find(".typeinfo") != std::string::npos ||
                filename_lower.find(".descriptor") != std::string::npos ||
                filename_lower.find(".dsd") != std::string::npos ||
                filename_lower.find(".ef_") != std::string::npos) {
                result.type = FileType::Metadata;
                result.type_name = "Metadata";
            }
        }

        // For XML files, extract root element
        if (result.type == FileType::XML) {
            result.xml_root_element = extract_xml_root_element(header);
            result.mime_type = "application/xml";
        }
        else if (result.type == FileType::W2D) {
            result.mime_type = "application/x-w2d";
        }
        else if (result.type == FileType::Image) {
            result.mime_type = "image/*";
        }
        else if (result.type == FileType::Font) {
            result.mime_type = "font/*";
        }
        else if (result.type == FileType::Metadata) {
            result.mime_type = "application/octet-stream";
        }

    } catch (const std::exception& e) {
        Logger::instance().warning("FileClassifier: Failed to classify " + file_path + ": " + e.what());
    }

    return result;
}

std::vector<std::uint8_t> FileClassifier::read_file_header(const std::string& file_path, size_t max_bytes)
{
    std::vector<std::uint8_t> header;
    try {
        std::ifstream file(file_path, std::ios::binary);
        if (!file.is_open()) {
            return header;
        }

        // Read up to max_bytes from the file
        std::vector<char> buffer(max_bytes);
        file.read(buffer.data(), max_bytes);
        std::streamsize bytes_read = file.gcount();
        file.close();

        header.resize(bytes_read);
        std::copy(buffer.begin(), buffer.begin() + bytes_read, header.begin());
    } catch (...) {
        // Return empty header on error
    }
    return header;
}

FileType FileClassifier::detect_type_from_magic(const std::vector<std::uint8_t>& header)
{
    if (header.size() < 2) {
        return FileType::Unknown;
    }

    // Check for XML (<?xml or whitespace + <?xml)
    const std::string xml_sig = "<?xml";
    if (header.size() >= xml_sig.length()) {
        std::string header_str(header.begin(), header.begin() + std::min(header.size(), xml_sig.length() + 10));
        if (header_str.find(xml_sig) != std::string::npos) {
            return FileType::XML;
        }
    }

    // Check for alternative XML start (<root_element)
    if (header[0] == '<' && header.size() > 1 && std::isalpha(header[1])) {
        return FileType::XML;
    }

    // W2D magic: W2D (0x57 0x32 0x44) or WHIP
    if (header.size() >= 4) {
        if (header[0] == 0x57 && header[1] == 0x32 && header[2] == 0x44) {  // "W2D"
            return FileType::W2D;
        }
        if (header[0] == 0x57 && header[1] == 0x48 && header[2] == 0x49 && header[3] == 0x50) {  // "WHIP"
            return FileType::W2D;
        }
    }

    // PNG: 0x89 0x50 0x4E 0x47
    if (header.size() >= 4 && header[0] == 0x89 && header[1] == 0x50 && header[2] == 0x4E && header[3] == 0x47) {
        return FileType::Image;
    }

    // JPEG: 0xFF 0xD8 0xFF
    if (header.size() >= 3 && header[0] == 0xFF && header[1] == 0xD8 && header[2] == 0xFF) {
        return FileType::Image;
    }

    // GIF: 0x47 0x49 0x46 ("GIF")
    if (header.size() >= 3 && header[0] == 0x47 && header[1] == 0x49 && header[2] == 0x46) {
        return FileType::Image;
    }

    // BMP: 0x42 0x4D ("BM")
    if (header.size() >= 2 && header[0] == 0x42 && header[1] == 0x4D) {
        return FileType::Image;
    }

    // TIFF: 0x49 0x49 0x2A 0x00 (little-endian) or 0x4D 0x4D 0x00 0x2A (big-endian)
    if (header.size() >= 4) {
        if ((header[0] == 0x49 && header[1] == 0x49 && header[2] == 0x2A && header[3] == 0x00) ||
            (header[0] == 0x4D && header[1] == 0x4D && header[2] == 0x00 && header[3] == 0x2A)) {
            return FileType::Image;
        }
    }

    // TrueType Font: 0x00 0x01 0x00 0x00
    if (header.size() >= 4 && header[0] == 0x00 && header[1] == 0x01 && header[2] == 0x00 && header[3] == 0x00) {
        return FileType::Font;
    }

    // OpenType Font: "OTTO"
    if (header.size() >= 4 && header[0] == 0x4F && header[1] == 0x54 && header[2] == 0x54 && header[3] == 0x4F) {
        return FileType::Font;
    }

    // PostScript Type 1 Font: "%!"
    if (header.size() >= 2 && header[0] == 0x25 && header[1] == 0x21) {
        return FileType::Font;
    }

    // ZIP (metadata/nested): 0x50 0x4B 0x03 0x04
    if (header.size() >= 4 && header[0] == 0x50 && header[1] == 0x4B && header[2] == 0x03 && header[3] == 0x04) {
        return FileType::Metadata;
    }

    return FileType::Unknown;
}

std::string FileClassifier::extract_xml_root_element(const std::vector<std::uint8_t>& content)
{
    if (content.empty()) {
        return "";
    }

    // Convert to string
    std::string content_str(content.begin(), content.end());

    // Find the first element tag (after <?xml declaration if present)
    size_t pos = content_str.find('<');
    if (pos == std::string::npos) {
        return "";
    }

    // Skip past <?xml ... ?> if it exists
    if (content_str.substr(pos, 5) == "<?xml") {
        pos = content_str.find('>', pos);
        if (pos == std::string::npos) {
            return "";
        }
        pos = content_str.find('<', pos);
        if (pos == std::string::npos) {
            return "";
        }
    }

    // Extract root element name
    // Format: <ElementName or <ElementName space or <ElementName>
    size_t start = pos + 1;  // Skip '<'
    size_t end = start;

    while (end < content_str.length() &&
           (std::isalnum(content_str[end]) || content_str[end] == '_' || 
            content_str[end] == '-' || content_str[end] == ':')) {
        end++;
    }

    if (end > start) {
        return content_str.substr(start, end - start);
    }

    return "";
}

std::string FileClassifier::bytes_to_hex(const std::vector<std::uint8_t>& bytes, size_t limit)
{
    std::ostringstream oss;
    size_t count = std::min(bytes.size(), limit);
    for (size_t i = 0; i < count; i++) {
        if (i > 0) oss << " ";
        oss << std::hex << std::setfill('0') << std::setw(2) << (int)bytes[i];
    }
    return oss.str();
}

std::string FileClassifier::file_type_to_string(FileType type)
{
    switch (type) {
        case FileType::XML:       return "XML";
        case FileType::W2D:       return "W2D";
        case FileType::Image:     return "Image";
        case FileType::Font:      return "Font";
        case FileType::Metadata:  return "Metadata";
        case FileType::Unknown:   return "Unknown";
        default:                  return "Unknown";
    }
}

bool FileClassifier::write_manifest(const std::string& output_path)
{
    try {
        nlohmann::json manifest;
        manifest["scan_type"] = "Internal File Classification";
        manifest["total_files"] = classifications_.size();
        manifest["classifications"] = nlohmann::json::array();

        // Count by type
        std::map<std::string, int> type_counts;
        for (const auto& c : classifications_) {
            type_counts[c.type_name]++;
        }

        // Add classifications to manifest
        for (size_t i = 0; i < classifications_.size(); i++) {
            const auto& c = classifications_[i];
            nlohmann::json entry;
            entry["index"] = i;
            entry["filename"] = c.filename;
            entry["path"] = c.full_path;
            entry["size"] = c.file_size;
            entry["type"] = c.type_name;
            entry["magic_bytes"] = c.magic_bytes;
            if (!c.xml_root_element.empty()) {
                entry["xml_root_element"] = c.xml_root_element;
            }
            if (!c.mime_type.empty()) {
                entry["mime_type"] = c.mime_type;
            }
            manifest["classifications"].push_back(entry);
        }

        // Add summary statistics
        nlohmann::json summary;
        summary["total_files"] = classifications_.size();
        for (const auto& [type, count] : type_counts) {
            summary[type] = count;
        }
        manifest["summary"] = summary;

        // Write to file
        std::filesystem::create_directories(std::filesystem::path(output_path).parent_path());
        std::ofstream file(output_path);
        if (!file.is_open()) {
            error_message_ = "Failed to open manifest file for writing: " + output_path;
            Logger::instance().error("FileClassifier: " + error_message_);
            return false;
        }

        file << manifest.dump(2) << std::endl;
        file.close();

        std::ostringstream msg;
        msg << "FileClassifier: Manifest written to " << output_path;
        Logger::instance().info(msg.str());

        return true;
    } catch (const std::exception& e) {
        error_message_ = std::string("Failed to write manifest: ") + e.what();
        Logger::instance().error("FileClassifier: " + error_message_);
        return false;
    }
}

}  // namespace dwf_extractor
