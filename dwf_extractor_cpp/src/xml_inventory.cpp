#include "xml_inventory.h"
#include "logger.h"

#include <fstream>
#include <sstream>
#include <algorithm>
#include <cctype>
#include <iomanip>
#include <cstring>
#include <regex>

namespace dwf_extractor {

nlohmann::json InventoryEntry::to_json() const {
    nlohmann::json j;
    j["index"] = index;
    j["filename"] = filename;
    j["path"] = path;
    j["size"] = file_size;
    j["type"] = type_name;
    j["magic_bytes"] = magic_bytes;
    
    if (xml_data.has_value()) {
        nlohmann::json xml_obj;
        xml_obj["root_element"] = xml_data.value().root_element;
        xml_obj["namespace"] = xml_data.value().namespace_uri;
        if (!xml_data.value().referenced_resources.empty()) {
            xml_obj["referenced_resources"] = xml_data.value().referenced_resources;
        }
        j["xml"] = xml_obj;
    }
    
    return j;
}

XmlInventory::XmlInventory() {
}

XmlInventory::~XmlInventory() {
}

bool XmlInventory::scan_directory(const std::string& directory_path) {
    try {
        std::filesystem::path dir_path(directory_path);
        
        if (!std::filesystem::exists(dir_path)) {
            error_message_ = "Directory does not exist: " + directory_path;
            Logger::instance().error(error_message_);
            return false;
        }

        entries_.clear();
        size_t index = 0;

        // Recursive scan of all files
        for (const auto& entry : std::filesystem::recursive_directory_iterator(dir_path)) {
            if (entry.is_regular_file()) {
                classify_file(entry.path(), index);
                ++index;
            }
        }

        std::string msg = "XmlInventory: Scanned " + std::to_string(entries_.size()) + " files from " + directory_path;
        Logger::instance().info(msg);
        return true;
    } catch (const std::exception& e) {
        error_message_ = "Error scanning directory: " + std::string(e.what());
        Logger::instance().error(error_message_);
        return false;
    }
}

void XmlInventory::classify_file(const std::filesystem::path& file_path, size_t index) {
    try {
        InventoryEntry entry;
        entry.index = index;
        entry.filename = file_path.filename().string();
        entry.path = file_path.string();
        entry.file_size = std::filesystem::file_size(file_path);

        // Read header for magic bytes and type detection
        auto header = read_file_header(file_path);
        entry.magic_bytes = bytes_to_hex(header);

        // Detect type
        entry.type = detect_type_from_magic(header, entry.filename);
        entry.type_name = file_type_to_string(entry.type);

        // For XML files, extract metadata
        if (entry.type == InventoryFileType::XML) {
            auto xml_meta = extract_xml_metadata(file_path);
            if (xml_meta.has_value()) {
                entry.xml_data = xml_meta;
            }
        }

        entries_.push_back(entry);
    } catch (const std::exception& e) {
        Logger::instance().warning("Failed to classify file " + file_path.string() + ": " + e.what());
    }
}

std::vector<std::uint8_t> XmlInventory::read_file_header(const std::filesystem::path& file_path, size_t max_bytes) {
    std::vector<std::uint8_t> header(max_bytes, 0);
    try {
        std::ifstream file(file_path, std::ios::binary);
        if (file.is_open()) {
            file.read(reinterpret_cast<char*>(header.data()), max_bytes);
            std::streamsize bytes_read = file.gcount();
            header.resize(bytes_read);
            file.close();
        }
    } catch (...) {
        // Silently fail - empty header is ok
    }
    return header;
}

InventoryFileType XmlInventory::detect_type_from_magic(const std::vector<std::uint8_t>& header, const std::string& filename) {
    if (header.empty()) {
        return InventoryFileType::Unknown;
    }

    // Check for XML
    if (header.size() >= 5) {
        if ((header[0] == '<' && (std::isalpha(header[1]) || header[1] == '?')) ||
            (header[0] == '<' && header[1] == '!' && header[2] == '-')) {
            return InventoryFileType::XML;
        }
        // XML with BOM
        if (header.size() >= 3 && header[0] == 0xEF && header[1] == 0xBB && header[2] == 0xBF) {
            if (header.size() > 3 && header[3] == '<') {
                return InventoryFileType::XML;
            }
        }
    }

    // Check for W2D/WHIP
    if (header.size() >= 4) {
        std::uint32_t sig;
        std::memcpy(&sig, header.data(), sizeof(sig));
        if (sig == 0x57324400 || sig == 0x57484950) {  // "W2D" or "WHIP"
            return InventoryFileType::W2D;
        }
    }

    // Check for images
    if (header.size() >= 4) {
        // PNG
        if (header[0] == 0x89 && header[1] == 0x50 && header[2] == 0x4E && header[3] == 0x47) {
            return InventoryFileType::Image;
        }
        // JPEG
        if (header[0] == 0xFF && header[1] == 0xD8 && header[2] == 0xFF) {
            return InventoryFileType::Image;
        }
        // GIF
        if (header[0] == 0x47 && header[1] == 0x49 && header[2] == 0x46) {
            return InventoryFileType::Image;
        }
        // BMP
        if (header[0] == 0x42 && header[1] == 0x4D) {
            return InventoryFileType::Image;
        }
        // TIFF
        std::uint32_t tiff_le, tiff_be;
        std::memcpy(&tiff_le, header.data(), sizeof(tiff_le));
        if (tiff_le == 0x49492A00 || tiff_le == 0x4D4D002A) {
            return InventoryFileType::Image;
        }
    }

    // Check for fonts
    if (header.size() >= 4) {
        // TrueType
        if (header[0] == 0x00 && header[1] == 0x01 && header[2] == 0x00 && header[3] == 0x00) {
            return InventoryFileType::Font;
        }
        // OpenType (OTTO)
        if (header[0] == 0x4F && header[1] == 0x54 && header[2] == 0x54 && header[3] == 0x4F) {
            return InventoryFileType::Font;
        }
        // PostScript
        if (header[0] == 0x25 && header[1] == 0x21) {  // %!
            return InventoryFileType::Font;
        }
    }

    // Check for ZIP (Resource archive)
    if (header.size() >= 4) {
        std::uint32_t zip_sig;
        std::memcpy(&zip_sig, header.data(), sizeof(zip_sig));
        if (zip_sig == 0x504B0304) {  // ZIP signature
            return InventoryFileType::Resource;
        }
    }

    // Extension-based fallback
    std::string ext = filename;
    std::transform(ext.begin(), ext.end(), ext.begin(), ::tolower);
    
    if (ext.find(".typeinfo") != std::string::npos ||
        ext.find(".descriptor") != std::string::npos ||
        ext.find(".dsd") != std::string::npos ||
        ext.find(".ef_") != std::string::npos) {
        return InventoryFileType::Metadata;
    }

    return InventoryFileType::Unknown;
}

std::optional<XmlMetadata> XmlInventory::extract_xml_metadata(const std::filesystem::path& file_path) {
    try {
        auto header = read_file_header(file_path, 4096);  // Read more for XML extraction
        
        if (header.empty()) {
            return std::nullopt;
        }

        XmlMetadata metadata;
        
        // Extract root element
        metadata.root_element = extract_xml_root_element(header);
        if (metadata.root_element.empty()) {
            return std::nullopt;  // Not a valid XML file
        }

        // Extract namespace
        metadata.namespace_uri = extract_xml_namespace(header);

        // Extract referenced resources
        metadata.referenced_resources = extract_referenced_resources(header);

        return metadata;
    } catch (const std::exception& e) {
        Logger::instance().debug("Failed to extract XML metadata: " + std::string(e.what()));
        return std::nullopt;
    }
}

std::string XmlInventory::extract_xml_root_element(const std::vector<std::uint8_t>& header) {
    try {
        // Convert to string
        std::string content(header.begin(), header.end());
        
        // Skip XML declaration if present
        size_t start = content.find('<');
        if (start == std::string::npos) {
            return "";
        }

        // Skip XML declaration
        if (content.substr(start, 5) == "<?xml") {
            start = content.find('<', start + 1);
            if (start == std::string::npos) {
                return "";
            }
        }

        // Skip DOCTYPE if present
        if (content.substr(start, 9) == "<!DOCTYPE") {
            start = content.find('<', start + 1);
            if (start == std::string::npos) {
                return "";
            }
        }

        if (start >= content.size()) {
            return "";
        }

        // Extract tag name: <tagname or <tagname:prefix
        size_t pos = start + 1;
        if (pos >= content.size()) {
            return "";
        }

        // Skip whitespace and comments
        if (content[pos] == '!') {
            // Comment or CDATA
            return "";
        }

        // Extract tag name (alphanumeric, :, -, _)
        std::string tag_name;
        while (pos < content.size() && (std::isalnum(content[pos]) || content[pos] == ':' || 
                                         content[pos] == '-' || content[pos] == '_' || content[pos] == '.')) {
            tag_name += content[pos];
            ++pos;
        }

        return tag_name;
    } catch (...) {
        return "";
    }
}

std::string XmlInventory::extract_xml_namespace(const std::vector<std::uint8_t>& header) {
    try {
        std::string content(header.begin(), header.end());
        
        // Find root element
        size_t root_start = content.find('<');
        if (root_start == std::string::npos) {
            return "";
        }

        // Find end of root element tag (> or space or />)
        size_t tag_end = content.find_first_of(" >/" , root_start + 1);
        if (tag_end == std::string::npos) {
            return "";
        }

        std::string root_tag = content.substr(root_start, tag_end - root_start + 1);

        // Look for xmlns or xmlns:* attributes
        std::regex xmlns_pattern(R"(xmlns(?::[\w-]+)?\s*=\s*['\"]([^'\"]*)['\"])");
        std::smatch match;
        
        if (std::regex_search(root_tag, match, xmlns_pattern)) {
            return match[1].str();
        }

        return "";
    } catch (...) {
        return "";
    }
}

std::vector<std::string> XmlInventory::extract_referenced_resources(const std::vector<std::uint8_t>& header) {
    std::vector<std::string> resources;
    
    try {
        std::string content(header.begin(), header.end());
        
        // Find root element boundaries
        size_t root_start = content.find('<');
        if (root_start == std::string::npos) {
            return resources;
        }

        // Find end of root element tag
        size_t tag_end = content.find_first_of(">", root_start);
        if (tag_end == std::string::npos) {
            return resources;
        }

        std::string root_tag = content.substr(root_start, tag_end - root_start + 1);

        // Look for common resource references: href, src, file, resource, sourceKey, etc.
        std::regex resource_pattern(R"((?:href|src|file|resource|sourceKey|path)\s*=\s*['\"]([^'\"]*)['\"])");
        
        std::smatch match;
        std::string::const_iterator search_start(root_tag.cbegin());
        
        while (std::regex_search(search_start, root_tag.cend(), match, resource_pattern)) {
            std::string ref = match[1].str();
            
            // Filter out empty refs and common non-resource values
            if (!ref.empty() && ref != "." && ref != ".." && ref.find("://") == std::string::npos) {
                // Check if not already in list
                if (std::find(resources.begin(), resources.end(), ref) == resources.end()) {
                    resources.push_back(ref);
                }
            }
            
            search_start = match.suffix().first;
        }
    } catch (...) {
        // Silently fail
    }
    
    return resources;
}

std::string XmlInventory::file_type_to_string(InventoryFileType type) const {
    switch (type) {
        case InventoryFileType::XML:
            return "XML";
        case InventoryFileType::W2D:
            return "W2D";
        case InventoryFileType::Image:
            return "Image";
        case InventoryFileType::Font:
            return "Font";
        case InventoryFileType::Resource:
            return "Resource";
        case InventoryFileType::Metadata:
            return "Metadata";
        case InventoryFileType::Unknown:
        default:
            return "Unknown";
    }
}

std::string XmlInventory::bytes_to_hex(const std::vector<std::uint8_t>& bytes, size_t limit) const {
    std::ostringstream oss;
    size_t count = std::min(bytes.size(), limit);
    
    for (size_t i = 0; i < count; ++i) {
        if (i > 0) {
            oss << " ";
        }
        oss << std::hex << std::setw(2) << std::setfill('0') << static_cast<int>(bytes[i]);
    }
    
    return oss.str();
}

bool XmlInventory::write_manifest(const std::string& output_path) {
    try {
        // Create output directory if needed
        std::filesystem::path output_file(output_path);
        std::filesystem::create_directories(output_file.parent_path());

        // Build JSON structure
        nlohmann::json manifest;
        manifest["scan_type"] = "XML Inventory";
        manifest["total_files"] = entries_.size();
        manifest["timestamp"] = "2026-07-07";

        // Add all entries
        nlohmann::json entries_array = nlohmann::json::array();
        for (const auto& entry : entries_) {
            entries_array.push_back(entry.to_json());
        }
        manifest["entries"] = entries_array;

        // Add summary
        nlohmann::json summary;
        size_t xml_count = 0, w2d_count = 0, image_count = 0, font_count = 0, 
               resource_count = 0, metadata_count = 0, unknown_count = 0;

        for (const auto& entry : entries_) {
            switch (entry.type) {
                case InventoryFileType::XML:
                    ++xml_count;
                    break;
                case InventoryFileType::W2D:
                    ++w2d_count;
                    break;
                case InventoryFileType::Image:
                    ++image_count;
                    break;
                case InventoryFileType::Font:
                    ++font_count;
                    break;
                case InventoryFileType::Resource:
                    ++resource_count;
                    break;
                case InventoryFileType::Metadata:
                    ++metadata_count;
                    break;
                case InventoryFileType::Unknown:
                    ++unknown_count;
                    break;
            }
        }

        summary["XML"] = xml_count;
        summary["W2D"] = w2d_count;
        summary["Image"] = image_count;
        summary["Font"] = font_count;
        summary["Resource"] = resource_count;
        summary["Metadata"] = metadata_count;
        summary["Unknown"] = unknown_count;
        summary["total_files"] = entries_.size();

        manifest["summary"] = summary;

        // Write to file
        std::ofstream out_file(output_file);
        out_file << manifest.dump(2);
        out_file.close();

        std::string msg = "XmlInventory: Manifest written to " + output_path;
        Logger::instance().info(msg);
        return true;
    } catch (const std::exception& e) {
        error_message_ = "Failed to write manifest: " + std::string(e.what());
        Logger::instance().error(error_message_);
        return false;
    }
}

}  // namespace dwf_extractor
