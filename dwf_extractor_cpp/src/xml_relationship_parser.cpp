#include "xml_relationship_parser.h"
#include "logger.h"

#include <fstream>
#include <sstream>
#include <algorithm>
#include <cctype>
#include <iomanip>
#include <regex>

namespace dwf_extractor {

nlohmann::json RelationshipNode::to_json() const {
    nlohmann::json j;
    j["node"] = node;
    j["type"] = file_type;
    
    // Add references array
    nlohmann::json refs_array = nlohmann::json::array();
    for (const auto& ref : references) {
        nlohmann::json ref_obj;
        ref_obj["target"] = ref.target;
        ref_obj["type"] = ref.type;
        ref_obj["keyword"] = ref.keyword;
        refs_array.push_back(ref_obj);
    }
    j["references"] = refs_array;
    j["reference_count"] = references.size();
    
    // Add referenced_by array
    j["referenced_by"] = referenced_by;
    j["referenced_by_count"] = referenced_by.size();
    
    return j;
}

XmlRelationshipParser::XmlRelationshipParser() {
}

XmlRelationshipParser::~XmlRelationshipParser() {
}

bool XmlRelationshipParser::parse_xml_files(const std::string& extracted_dir, const std::string& inventory_path) {
    try {
        // Load file types from inventory
        if (!load_file_types(inventory_path)) {
            return false;
        }

        std::filesystem::path dir_path(extracted_dir);
        if (!std::filesystem::exists(dir_path)) {
            error_message_ = "Directory does not exist: " + extracted_dir;
            Logger::instance().error(error_message_);
            return false;
        }

        size_t xml_files_parsed = 0;

        // Scan all XML files recursively
        for (const auto& entry : std::filesystem::recursive_directory_iterator(dir_path)) {
            if (entry.is_regular_file()) {
                std::string filename = entry.path().filename().string();
                
                // Check if it's an XML file based on extension
                std::string ext = filename;
                std::transform(ext.begin(), ext.end(), ext.begin(), ::tolower);
                
                if (ext.find(".xml") != std::string::npos) {
                    // Get file type from map
                    auto it = file_type_map_.find(filename);
                    std::string file_type = (it != file_type_map_.end()) ? it->second : "XML";
                    
                    parse_xml_file(entry.path(), file_type);
                    ++xml_files_parsed;
                }
            }
        }

        // Build reverse references
        build_reverse_references();

        std::string msg = "XmlRelationshipParser: Parsed " + std::to_string(xml_files_parsed) + 
                         " XML files, found " + std::to_string(graph_.nodes.size()) + " unique files";
        Logger::instance().info(msg);
        return true;
    } catch (const std::exception& e) {
        error_message_ = "Error parsing XML files: " + std::string(e.what());
        Logger::instance().error(error_message_);
        return false;
    }
}

bool XmlRelationshipParser::load_file_types(const std::string& inventory_path) {
    try {
        std::ifstream file(inventory_path);
        if (!file.is_open()) {
            // Inventory might not exist, continue with defaults
            Logger::instance().warning("Inventory file not found: " + inventory_path);
            return true;
        }

        nlohmann::json inventory;
        file >> inventory;
        file.close();

        // Build map of filename -> type
        if (inventory.contains("entries") && inventory["entries"].is_array()) {
            for (const auto& entry : inventory["entries"]) {
                if (entry.contains("filename") && entry.contains("type")) {
                    std::string filename = entry["filename"].get<std::string>();
                    std::string type = entry["type"].get<std::string>();
                    file_type_map_[filename] = type;
                }
            }
        }

        std::string msg = "XmlRelationshipParser: Loaded file types for " + std::to_string(file_type_map_.size()) + " files";
        Logger::instance().info(msg);
        return true;
    } catch (const std::exception& e) {
        Logger::instance().warning("Failed to load inventory: " + std::string(e.what()));
        return true;  // Continue with defaults
    }
}

void XmlRelationshipParser::parse_xml_file(const std::filesystem::path& file_path, const std::string& file_type) {
    try {
        std::string filename = file_path.filename().string();
        std::string content = read_file_content(file_path);
        
        if (content.empty()) {
            return;
        }

        // Extract relationships from content
        auto references = extract_references(content, file_path.parent_path());
        
        if (!references.empty()) {
            auto& node = get_or_create_node(filename, file_type);
            node.references = references;
            graph_.total_relationships += references.size();
        } else {
            // Still create node even if no references
            get_or_create_node(filename, file_type);
        }
    } catch (const std::exception& e) {
        Logger::instance().debug("Error parsing XML file: " + std::string(e.what()));
    }
}

std::vector<Relationship> XmlRelationshipParser::extract_references(const std::string& content, const std::filesystem::path& base_dir) {
    std::vector<Relationship> references;
    std::set<std::string> seen_targets;  // Avoid duplicates

    // Keywords to search for
    const std::vector<std::string> keywords = {
        "Relationships", "Target", "Source", "Sheet", "Page", "Section",
        "Resource", "Graphic", "W2D", "Model", "Document", "href", "target",
        "sourceKey", "content", "modelId"
    };

    for (const auto& keyword : keywords) {
        auto keyword_refs = find_keyword_references(content, keyword);
        for (auto& ref : keyword_refs) {
            std::string normalized = normalize_path(ref.target);
            if (!normalized.empty() && is_valid_reference(normalized) && seen_targets.find(normalized) == seen_targets.end()) {
                ref.target = normalized;
                references.push_back(ref);
                seen_targets.insert(normalized);
                
                // Update keyword statistics
                graph_.keyword_counts[keyword]++;
                graph_.relationship_type_counts[ref.type]++;
            }
        }
    }

    return references;
}

std::vector<Relationship> XmlRelationshipParser::find_keyword_references(const std::string& content, const std::string& keyword) {
    std::vector<Relationship> references;
    
    try {
        // Case-insensitive search for keyword
        std::string lower_content = content;
        std::transform(lower_content.begin(), lower_content.end(), lower_content.begin(), ::tolower);
        
        std::string lower_keyword = keyword;
        std::transform(lower_keyword.begin(), lower_keyword.end(), lower_keyword.begin(), ::tolower);
        
        // Find all occurrences of keyword
        size_t pos = 0;
        while ((pos = lower_content.find(lower_keyword, pos)) != std::string::npos) {
            // Look for nearby attributes that might contain file references
            // Search backwards for opening tag
            size_t tag_start = lower_content.rfind('<', pos);
            // Search forwards for closing of this element or end of tag
            size_t tag_end = lower_content.find('>', pos);
            
            if (tag_start != std::string::npos && tag_end != std::string::npos) {
                std::string tag_content = content.substr(tag_start, tag_end - tag_start + 1);
                
                // Look for attributes containing file references
                std::vector<std::string> attr_names = {"href", "target", "sourceKey", "content", "modelId", "file", "path", "resource"};
                
                for (const auto& attr : attr_names) {
                    // Search for attribute="value" pattern
                    std::regex attr_regex(attr + R"(\s*=\s*['\"]([^'\"]*)['\"])");
                    std::smatch match;
                    
                    if (std::regex_search(tag_content, match, attr_regex)) {
                        std::string attr_value = match[1].str();
                        auto rel = parse_attribute_value(attr_value, attr, keyword);
                        if (rel.has_value()) {
                            references.push_back(rel.value());
                        }
                    }
                }
            }
            
            pos += lower_keyword.length();
        }
    } catch (...) {
        // Silently fail
    }
    
    return references;
}

std::optional<Relationship> XmlRelationshipParser::parse_attribute_value(const std::string& attr_value, const std::string& attr_name, const std::string& keyword) {
    if (attr_value.empty()) {
        return std::nullopt;
    }

    // Filter out non-file references
    if (attr_value.find("://") != std::string::npos) {  // URLs
        return std::nullopt;
    }
    
    if (attr_value == "." || attr_value == ".." || attr_value == "/") {
        return std::nullopt;
    }

    // Extract filename if it's a path
    std::string filename = attr_value;
    size_t last_slash = attr_value.find_last_of("/\\");
    if (last_slash != std::string::npos) {
        filename = attr_value.substr(last_slash + 1);
    }

    if (filename.empty() || filename.length() > 256) {  // Reasonable filename length
        return std::nullopt;
    }

    Relationship rel;
    rel.target = filename;
    rel.type = attr_name;
    rel.keyword = keyword;
    
    return rel;
}

std::string XmlRelationshipParser::normalize_path(const std::string& path) const {
    if (path.empty()) {
        return "";
    }

    // Get just the filename
    std::string normalized = path;
    
    // Convert to lowercase for comparison
    std::transform(normalized.begin(), normalized.end(), normalized.begin(), ::tolower);
    
    // Remove leading ./ or ../
    while (normalized.find("./") == 0 || normalized.find(".\\") == 0) {
        normalized = normalized.substr(2);
    }
    
    while (normalized.find("../") == 0 || normalized.find("..\\") == 0) {
        normalized = normalized.substr(3);
    }
    
    // Extract just the filename if it's a path
    size_t last_slash = normalized.find_last_of("/\\");
    if (last_slash != std::string::npos) {
        normalized = normalized.substr(last_slash + 1);
    }

    return normalized;
}

bool XmlRelationshipParser::is_valid_reference(const std::string& normalized_path) const {
    if (normalized_path.empty() || normalized_path.length() > 256) {
        return false;
    }

    // Check if it looks like a filename
    if (normalized_path.find('.') == std::string::npos) {
        return false;  // No extension
    }

    // Check if it's in our known files
    for (const auto& entry : file_type_map_) {
        if (normalize_path(entry.first) == normalized_path) {
            return true;
        }
    }

    return false;
}

void XmlRelationshipParser::build_reverse_references() {
    // Build a map from target filename to source nodes
    std::map<std::string, std::vector<std::string>> target_to_sources;
    
    for (const auto& node : graph_.nodes) {
        for (const auto& ref : node.references) {
            target_to_sources[ref.target].push_back(node.node);
        }
    }
    
    // Add reverse references to each node
    for (auto& node : graph_.nodes) {
        std::string normalized_node = normalize_path(node.node);
        
        // Find all sources that reference this node
        for (const auto& pair : target_to_sources) {
            if (normalize_path(pair.first) == normalized_node) {
                for (const auto& source : pair.second) {
                    // Add unique sources
                    if (std::find(node.referenced_by.begin(), node.referenced_by.end(), source) == node.referenced_by.end()) {
                        node.referenced_by.push_back(source);
                    }
                }
            }
        }
    }
}

std::string XmlRelationshipParser::read_file_content(const std::filesystem::path& file_path, size_t max_bytes) {
    try {
        std::ifstream file(file_path, std::ios::binary);
        if (!file.is_open()) {
            return "";
        }

        std::vector<char> buffer(max_bytes);
        file.read(buffer.data(), max_bytes);
        std::streamsize bytes_read = file.gcount();
        file.close();

        return std::string(buffer.data(), bytes_read);
    } catch (...) {
        return "";
    }
}

RelationshipNode& XmlRelationshipParser::get_or_create_node(const std::string& filename, const std::string& file_type) {
    // Check if node already exists
    for (auto& node : graph_.nodes) {
        if (normalize_path(node.node) == normalize_path(filename)) {
            return node;
        }
    }

    // Create new node
    RelationshipNode node;
    node.node = filename;
    node.file_type = file_type;
    graph_.nodes.push_back(node);
    
    return graph_.nodes.back();
}

RelationshipNode* XmlRelationshipParser::find_node(const std::string& filename) {
    std::string normalized = normalize_path(filename);
    
    for (auto& node : graph_.nodes) {
        if (normalize_path(node.node) == normalized) {
            return &node;
        }
    }
    
    return nullptr;
}

bool XmlRelationshipParser::write_manifest(const std::string& output_path) {
    try {
        // Create output directory if needed
        std::filesystem::path output_file(output_path);
        std::filesystem::create_directories(output_file.parent_path());

        // Build main JSON structure
        nlohmann::json manifest;
        manifest["graph_type"] = "XML Relationship Graph";
        manifest["total_nodes"] = graph_.nodes.size();
        manifest["total_relationships"] = graph_.total_relationships;
        manifest["timestamp"] = "2026-07-07";

        // Add all nodes
        nlohmann::json nodes_array = nlohmann::json::array();
        for (const auto& node : graph_.nodes) {
            nodes_array.push_back(node.to_json());
        }
        manifest["nodes"] = nodes_array;

        // Add statistics
        nlohmann::json stats;
        
        // Relationship type statistics
        nlohmann::json type_stats;
        for (const auto& pair : graph_.relationship_type_counts) {
            type_stats[pair.first] = pair.second;
        }
        stats["by_relationship_type"] = type_stats;
        
        // Keyword statistics
        nlohmann::json keyword_stats;
        for (const auto& pair : graph_.keyword_counts) {
            keyword_stats[pair.first] = pair.second;
        }
        stats["by_keyword"] = keyword_stats;

        // Connection statistics
        size_t connected_nodes = 0;
        size_t nodes_with_references = 0;
        size_t nodes_with_reverse_refs = 0;

        for (const auto& node : graph_.nodes) {
            if (!node.references.empty()) {
                nodes_with_references++;
            }
            if (!node.referenced_by.empty()) {
                nodes_with_reverse_refs++;
            }
            if (!node.references.empty() || !node.referenced_by.empty()) {
                connected_nodes++;
            }
        }

        stats["total_connected_nodes"] = connected_nodes;
        stats["nodes_with_references"] = nodes_with_references;
        stats["nodes_with_reverse_references"] = nodes_with_reverse_refs;
        stats["isolated_nodes"] = graph_.nodes.size() - connected_nodes;

        manifest["statistics"] = stats;

        // Write to file
        std::ofstream out_file(output_file);
        out_file << manifest.dump(2);
        out_file.close();

        std::string msg = "XmlRelationshipParser: Relationship graph written to " + output_path;
        Logger::instance().info(msg);
        return true;
    } catch (const std::exception& e) {
        error_message_ = "Failed to write relationship graph: " + std::string(e.what());
        Logger::instance().error(error_message_);
        return false;
    }
}

}  // namespace dwf_extractor
