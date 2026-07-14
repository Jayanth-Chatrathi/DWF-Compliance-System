#pragma once

#include <string>
#include <vector>
#include <map>
#include <optional>
#include "logger.h"
#include <nlohmann/json.hpp>

namespace dwf_extractor {

struct NamespaceOccurrence {
    std::string prefix;      // namespace prefix (empty string for default namespace)
    std::string uri;         // namespace URI
    int occurrence_count;    // number of times this namespace appears in the file
    std::string location;    // element where namespace is declared
};

struct NamespaceUsage {
    std::string uri;
    std::vector<std::string> files_using_it;  // list of filenames
    int total_occurrences;                     // total occurrences across all files
    std::map<std::string, int> occurrence_per_file;  // filename -> count
    
    void to_json(nlohmann::json& j) const;
};

struct NamespaceManifest {
    std::vector<NamespaceUsage> namespaces;
    std::map<std::string, int> namespace_prefix_map;  // prefix -> count
    int total_unique_uris;
    int total_unique_prefixes;
    int total_files_scanned;
    int total_occurrences;
    
    void to_json(nlohmann::json& j) const;
};

class NamespaceAnalyzer {
public:
    NamespaceAnalyzer();
    ~NamespaceAnalyzer() = default;

    // Scan a directory for XML files and extract all namespaces
    bool scan_xml_files(const std::string& directory);

    // Get namespace manifest
    const NamespaceManifest& manifest() const { return manifest_; }

    // Write manifest to JSON file
    bool write_manifest(const std::string& output_path);

    // Get error message from last operation
    std::string error_message() const { return error_message_; }

private:
    // Parse a single XML file for namespace declarations
    std::vector<NamespaceOccurrence> parse_xml_file(const std::string& file_path);

    // Extract namespace declarations from XML content
    std::vector<NamespaceOccurrence> extract_namespaces(const std::string& content);

    // Normalize namespace URI (remove extra whitespace)
    std::string normalize_uri(const std::string& uri);

    NamespaceManifest manifest_;
    std::string error_message_;
    std::map<std::string, NamespaceUsage> namespace_map_;
};

}
