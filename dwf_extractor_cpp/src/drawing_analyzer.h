#pragma once

#include <string>
#include <vector>
#include <map>
#include <nlohmann/json.hpp>
#include "logger.h"

namespace dwf_extractor {

enum class ResourceType {
    W2D,
    Sheet,
    Thumbnail,
    Font,
    Image,
    Metadata,
    Unknown
};

struct DrawingResource {
    std::string filename;
    ResourceType type;
    std::string mime_type;
    std::string role;       // "2d streaming graphics", "font", "thumbnail", etc.
    int64_t size;           // file size in bytes
    std::string href;       // reference path
    
    void to_json(nlohmann::json& j) const;
    static ResourceType classify_resource(const std::string& mime_type, const std::string& role);
};

struct DrawingSheet {
    std::string name;              // Sheet name/title
    std::string section_type;      // e.g., "com.autodesk.dwf.ePlot"
    std::string section_id;        // Internal section identifier
    std::string provider;          // Provider (e.g., "AutoCAD")
    std::string source_file;       // Original DWG file
    
    std::vector<std::string> w2d_files;        // W2D graphics files
    std::vector<std::string> font_files;       // Font files
    std::vector<std::string> image_files;      // Thumbnail/image files
    std::vector<std::string> metadata_files;   // Metadata/descriptor XML files
    std::vector<std::string> other_files;      // Other associated files
    
    int total_resources;
    
    void to_json(nlohmann::json& j) const;
};

struct DrawingManifest {
    std::vector<DrawingSheet> sheets;
    std::map<std::string, int> resource_type_counts;  // resource counts by type
    int total_sheets;
    int total_w2d_files;
    int total_fonts;
    int total_images;
    int total_resources;
    
    void to_json(nlohmann::json& j) const;
};

class DrawingAnalyzer {
public:
    DrawingAnalyzer();
    ~DrawingAnalyzer() = default;

    // Parse manifest and relationship graph to extract drawing resources
    bool analyze_drawings(const std::string& extracted_dir, 
                         const std::string& manifest_path,
                         const std::string& relationship_graph_path);

    // Get drawing manifest
    const DrawingManifest& manifest() const { return manifest_; }

    // Write manifest to JSON file
    bool write_manifest(const std::string& output_path);

    // Get error message from last operation
    std::string error_message() const { return error_message_; }

private:
    // Parse manifest.xml for sheet/section information
    bool parse_manifest_xml(const std::string& manifest_path);

    // Extract sheet information from XML element
    DrawingSheet extract_sheet_info(const std::string& section_element);

    // Extract resources from a section
    std::vector<DrawingResource> extract_resources(const std::string& section_element);

    // Parse resource element to extract metadata
    DrawingResource parse_resource_element(const std::string& resource_element);

    // Extract attribute value from XML
    std::string extract_attribute(const std::string& element, const std::string& attr_name);

    // Get file size from extracted files directory
    int64_t get_file_size(const std::string& filename);

    DrawingManifest manifest_;
    std::string error_message_;
    std::string extracted_dir_;
    std::map<std::string, int64_t> file_sizes_;  // Cache of file sizes
};

}
