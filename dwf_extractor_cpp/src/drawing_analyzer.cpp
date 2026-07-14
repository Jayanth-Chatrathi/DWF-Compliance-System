#include "drawing_analyzer.h"
#include <filesystem>
#include <fstream>
#include <regex>
#include <sstream>
#include <algorithm>

namespace dwf_extractor {

ResourceType DrawingResource::classify_resource(const std::string& mime_type, const std::string& role) {
    std::string mime_lower = mime_type;
    std::string role_lower = role;
    
    // Convert to lowercase
    std::transform(mime_lower.begin(), mime_lower.end(), mime_lower.begin(), ::tolower);
    std::transform(role_lower.begin(), role_lower.end(), role_lower.begin(), ::tolower);

    // Check for W2D
    if (mime_lower.find("w2d") != std::string::npos || 
        role_lower.find("streaming graphics") != std::string::npos ||
        role_lower.find("vector markup") != std::string::npos) {
        return ResourceType::W2D;
    }

    // Check for Fonts
    if (mime_lower.find("font") != std::string::npos) {
        return ResourceType::Font;
    }

    // Check for Images/Thumbnails
    if (mime_lower.find("image") != std::string::npos) {
        return ResourceType::Image;
    }
    
    if (role_lower.find("thumbnail") != std::string::npos) {
        return ResourceType::Thumbnail;
    }

    // Check for Metadata
    if (mime_lower.find("xml") != std::string::npos || 
        mime_lower.find("dsd") != std::string::npos) {
        return ResourceType::Metadata;
    }

    return ResourceType::Unknown;
}

void DrawingResource::to_json(nlohmann::json& j) const {
    j["filename"] = filename;
    j["type"] = (type == ResourceType::W2D ? "W2D" :
                 type == ResourceType::Font ? "Font" :
                 type == ResourceType::Image ? "Image" :
                 type == ResourceType::Thumbnail ? "Thumbnail" :
                 type == ResourceType::Metadata ? "Metadata" : "Unknown");
    j["mime_type"] = mime_type;
    j["role"] = role;
    j["size_bytes"] = size;
    j["href"] = href;
}

void DrawingSheet::to_json(nlohmann::json& j) const {
    j["name"] = name;
    j["section_type"] = section_type;
    j["section_id"] = section_id;
    j["provider"] = provider;
    j["source_file"] = source_file;
    j["w2d_files"] = w2d_files;
    j["font_files"] = font_files;
    j["image_files"] = image_files;
    j["metadata_files"] = metadata_files;
    j["other_files"] = other_files;
    j["total_resources"] = total_resources;
}

void DrawingManifest::to_json(nlohmann::json& j) const {
    j["total_sheets"] = total_sheets;
    j["total_w2d_files"] = total_w2d_files;
    j["total_fonts"] = total_fonts;
    j["total_images"] = total_images;
    j["total_resources"] = total_resources;
    j["resource_type_counts"] = resource_type_counts;
    
    nlohmann::json sheets_array = nlohmann::json::array();
    for (const auto& sheet : sheets) {
        nlohmann::json sheet_obj;
        sheet.to_json(sheet_obj);
        sheets_array.push_back(sheet_obj);
    }
    j["sheets"] = sheets_array;
}

DrawingAnalyzer::DrawingAnalyzer()
    : manifest_{}, error_message_{} {}

bool DrawingAnalyzer::analyze_drawings(const std::string& extracted_dir,
                                       const std::string& manifest_path,
                                       const std::string& relationship_graph_path) {
    try {
        extracted_dir_ = extracted_dir;
        
        // Build file size cache
        namespace fs = std::filesystem;
        for (const auto& entry : fs::recursive_directory_iterator(extracted_dir)) {
            if (entry.is_regular_file()) {
                std::string filename = entry.path().filename().string();
                file_sizes_[filename] = entry.file_size();
            }
        }

        // Parse manifest.xml
        if (!parse_manifest_xml(manifest_path)) {
            return false;
        }

        manifest_.total_sheets = manifest_.sheets.size();
        
        // Calculate totals
        for (const auto& sheet : manifest_.sheets) {
            manifest_.total_w2d_files += sheet.w2d_files.size();
            manifest_.total_fonts += sheet.font_files.size();
            manifest_.total_images += sheet.image_files.size();
            manifest_.total_resources += sheet.total_resources;
        }

        manifest_.resource_type_counts["W2D"] = manifest_.total_w2d_files;
        manifest_.resource_type_counts["Font"] = manifest_.total_fonts;
        manifest_.resource_type_counts["Image"] = manifest_.total_images;

        std::string msg = "DrawingAnalyzer: Analyzed " + std::to_string(manifest_.sheets.size()) + 
                         " drawing sheets with " + std::to_string(manifest_.total_resources) + 
                         " total resources";
        Logger::instance().info(msg);

        return true;
    } catch (const std::exception& e) {
        error_message_ = std::string("DrawingAnalyzer: Exception - ") + e.what();
        Logger::instance().error(error_message_);
        return false;
    }
}

bool DrawingAnalyzer::parse_manifest_xml(const std::string& manifest_path) {
    try {
        std::ifstream file(manifest_path);
        if (!file.is_open()) {
            error_message_ = "Failed to open manifest: " + manifest_path;
            return false;
        }

        std::stringstream buffer;
        buffer << file.rdbuf();
        std::string content = buffer.str();
        file.close();

        // Find all Section elements by looking for opening tag and finding matching closing tag
        size_t pos = 0;
        while ((pos = content.find("<dwf:Section", pos)) != std::string::npos) {
            // Find the end of opening tag (>)
            size_t open_tag_end = content.find(">", pos);
            if (open_tag_end == std::string::npos) break;

            // Find closing tag </dwf:Section>
            size_t close_tag_start = content.find("</dwf:Section>", open_tag_end);
            if (close_tag_start == std::string::npos) break;

            // Extract the entire section element
            std::string section_element = content.substr(pos, close_tag_start - pos + 14); // 14 is length of "</dwf:Section>"

            try {
                DrawingSheet sheet = extract_sheet_info(section_element);
                
                // Extract resources within this section
                auto resources = extract_resources(section_element);
                
                // Categorize resources
                for (const auto& resource : resources) {
                    sheet.total_resources++;
                    
                    switch (resource.type) {
                        case ResourceType::W2D:
                            sheet.w2d_files.push_back(resource.filename);
                            break;
                        case ResourceType::Font:
                            sheet.font_files.push_back(resource.filename);
                            break;
                        case ResourceType::Image:
                        case ResourceType::Thumbnail:
                            sheet.image_files.push_back(resource.filename);
                            break;
                        case ResourceType::Metadata:
                            sheet.metadata_files.push_back(resource.filename);
                            break;
                        default:
                            sheet.other_files.push_back(resource.filename);
                    }
                }

                manifest_.sheets.push_back(sheet);
            } catch (const std::exception& e) {
                Logger::instance().error(std::string("DrawingAnalyzer: Error parsing section - ") + e.what());
            }

            // Move to next section
            pos = close_tag_start + 1;
        }

        return true;
    } catch (const std::exception& e) {
        error_message_ = std::string("DrawingAnalyzer: Failed to parse manifest - ") + e.what();
        Logger::instance().error(error_message_);
        return false;
    }
}

DrawingSheet DrawingAnalyzer::extract_sheet_info(const std::string& section_element) {
    DrawingSheet sheet{};

    // Extract section attributes
    sheet.section_type = extract_attribute(section_element, "type");
    sheet.name = extract_attribute(section_element, "title");
    if (sheet.name.empty()) {
        sheet.name = extract_attribute(section_element, "name");
    }
    sheet.section_id = extract_attribute(section_element, "name");

    // Extract source provider and file
    std::regex source_pattern("<dwf:Source\\s+provider=\"([^\"]*)\"[^>]*href=\"([^\"]*)\"\\s*/>",
                             std::regex::icase);
    std::smatch source_match;
    if (std::regex_search(section_element, source_match, source_pattern)) {
        sheet.provider = source_match[1];
        sheet.source_file = source_match[2];
    }

    return sheet;
}

std::vector<DrawingResource> DrawingAnalyzer::extract_resources(const std::string& section_element) {
    std::vector<DrawingResource> resources;

    // Find all Resource elements: <dwf:Resource .../>
    std::regex resource_pattern("<dwf:Resource\\s+[^>]*/>", std::regex::icase);
    std::sregex_iterator iter(section_element.begin(), section_element.end(), resource_pattern);
    std::sregex_iterator end;

    for (; iter != end; ++iter) {
        std::string resource_element = iter->str();
        
        try {
            DrawingResource resource = parse_resource_element(resource_element);
            resources.push_back(resource);
        } catch (const std::exception& e) {
            Logger::instance().error(std::string("DrawingAnalyzer: Error parsing resource - ") + e.what());
            continue;
        }
    }

    return resources;
}

DrawingResource DrawingAnalyzer::parse_resource_element(const std::string& resource_element) {
    DrawingResource resource{};

    resource.mime_type = extract_attribute(resource_element, "mime");
    resource.role = extract_attribute(resource_element, "role");
    resource.href = extract_attribute(resource_element, "href");

    // Extract filename from href
    size_t last_slash = resource.href.find_last_of("\\/");
    if (last_slash != std::string::npos) {
        resource.filename = resource.href.substr(last_slash + 1);
    } else {
        resource.filename = resource.href;
    }

    // Classify resource type
    resource.type = DrawingResource::classify_resource(resource.mime_type, resource.role);

    // Get file size
    resource.size = get_file_size(resource.filename);

    return resource;
}

std::string DrawingAnalyzer::extract_attribute(const std::string& element, const std::string& attr_name) {
    // Pattern: attr_name="value" or attr_name='value'
    std::string pattern = attr_name + "\\s*=\\s*[\"']([^\"']*)[\"']";
    std::regex attr_pattern(pattern, std::regex::icase);
    
    std::smatch match;
    if (std::regex_search(element, match, attr_pattern)) {
        return match[1];
    }

    return "";
}

int64_t DrawingAnalyzer::get_file_size(const std::string& filename) {
    auto it = file_sizes_.find(filename);
    if (it != file_sizes_.end()) {
        return it->second;
    }

    // Search in subdirectories
    namespace fs = std::filesystem;
    try {
        for (const auto& entry : fs::recursive_directory_iterator(extracted_dir_)) {
            if (entry.is_regular_file() && 
                entry.path().filename().string() == filename) {
                int64_t size = entry.file_size();
                file_sizes_[filename] = size;
                return size;
            }
        }
    } catch (const std::exception&) {
        // Silently fail and return 0
    }

    return 0;
}

bool DrawingAnalyzer::write_manifest(const std::string& output_path) {
    try {
        nlohmann::json manifest_json;
        manifest_.to_json(manifest_json);

        std::ofstream output_file(output_path);
        if (!output_file.is_open()) {
            error_message_ = "Failed to open output file: " + output_path;
            Logger::instance().error(error_message_);
            return false;
        }

        output_file << manifest_json.dump(2);
        output_file.close();

        std::string msg = "DrawingAnalyzer: Manifest written to " + output_path;
        Logger::instance().info(msg);
        return true;
    } catch (const std::exception& e) {
        error_message_ = std::string("DrawingAnalyzer: Failed to write manifest - ") + e.what();
        Logger::instance().error(error_message_);
        return false;
    }
}

}
