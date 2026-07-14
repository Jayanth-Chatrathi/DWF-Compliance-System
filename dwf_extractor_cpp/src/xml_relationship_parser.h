#pragma once

#include <string>
#include <vector>
#include <map>
#include <set>
#include <optional>
#include <filesystem>
#include <nlohmann/json.hpp>

namespace dwf_extractor {

// Single relationship between two files
struct Relationship {
    std::string target;          // File being referenced
    std::string type;            // Relationship type (href, target, sourceKey, etc.)
    std::string keyword;         // Which keyword triggered this (Relationships, Sheet, Page, etc.)
};

// Graph node representing a file and its relationships
struct RelationshipNode {
    std::string node;            // Filename/path
    std::string file_type;       // XML, W2D, Image, etc.
    std::vector<Relationship> references;      // Files this node references
    std::vector<std::string> referenced_by;    // Files that reference this node
    
    // Convert to JSON
    nlohmann::json to_json() const;
};

// Relationship graph for entire extracted set
struct RelationshipGraph {
    std::vector<RelationshipNode> nodes;
    size_t total_relationships = 0;
    
    // Statistics by relationship type
    std::map<std::string, size_t> relationship_type_counts;
    
    // Statistics by keyword
    std::map<std::string, size_t> keyword_counts;
};

// Main relationship parser class
class XmlRelationshipParser {
public:
    XmlRelationshipParser();
    ~XmlRelationshipParser();

    // Parse all XML files and build relationship graph
    bool parse_xml_files(const std::string& extracted_dir, const std::string& inventory_path);

    // Write relationship graph to JSON
    bool write_manifest(const std::string& output_path = "output/relationship_graph.json");

    // Get the parsed graph
    const RelationshipGraph& graph() const { return graph_; }

    // Get error message
    const std::string& error_message() const { return error_message_; }

private:
    RelationshipGraph graph_;
    std::string error_message_;
    
    // Map of filename -> file type (loaded from inventory)
    std::map<std::string, std::string> file_type_map_;

    // Load file type information from inventory
    bool load_file_types(const std::string& inventory_path);

    // Parse a single XML file for relationships
    void parse_xml_file(const std::filesystem::path& file_path, const std::string& file_type);

    // Extract all referenced targets from XML content
    std::vector<Relationship> extract_references(const std::string& content, const std::filesystem::path& base_dir);

    // Search for relationship keywords and extract targets
    std::vector<Relationship> find_keyword_references(const std::string& content, const std::string& keyword);

    // Parse attribute value to extract file reference
    std::optional<Relationship> parse_attribute_value(const std::string& attr_value, const std::string& attr_name, const std::string& keyword);

    // Normalize file paths for comparison
    std::string normalize_path(const std::string& path) const;

    // Check if path references an extracted file
    bool is_valid_reference(const std::string& normalized_path) const;

    // Build reverse references (referenced_by)
    void build_reverse_references();

    // Read file content
    std::string read_file_content(const std::filesystem::path& file_path, size_t max_bytes = 65536);

    // Create or get node for a file
    RelationshipNode& get_or_create_node(const std::string& filename, const std::string& file_type);

    // Find existing node
    RelationshipNode* find_node(const std::string& filename);
};

}  // namespace dwf_extractor
