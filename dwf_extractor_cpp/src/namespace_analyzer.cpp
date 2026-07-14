#include "namespace_analyzer.h"
#include <filesystem>
#include <fstream>
#include <regex>
#include <algorithm>
#include <iomanip>
#include <sstream>

namespace dwf_extractor {

void NamespaceUsage::to_json(nlohmann::json& j) const {
    j["uri"] = uri;
    j["files_using_it"] = files_using_it;
    j["total_occurrences"] = total_occurrences;
    j["occurrence_per_file"] = occurrence_per_file;
}

void NamespaceManifest::to_json(nlohmann::json& j) const {
    j["total_unique_uris"] = total_unique_uris;
    j["total_unique_prefixes"] = total_unique_prefixes;
    j["total_files_scanned"] = total_files_scanned;
    j["total_occurrences"] = total_occurrences;
    j["namespace_prefix_summary"] = namespace_prefix_map;
    
    nlohmann::json ns_array = nlohmann::json::array();
    for (const auto& ns : namespaces) {
        nlohmann::json ns_obj;
        ns.to_json(ns_obj);
        ns_array.push_back(ns_obj);
    }
    j["namespaces"] = ns_array;
}

NamespaceAnalyzer::NamespaceAnalyzer()
    : manifest_{}, error_message_{} {}

bool NamespaceAnalyzer::scan_xml_files(const std::string& directory) {
    try {
        namespace fs = std::filesystem;
        
        int files_scanned = 0;
        int total_occurrences = 0;

        // Iterate through all files in the directory
        for (const auto& entry : fs::recursive_directory_iterator(directory)) {
            if (!entry.is_regular_file()) {
                continue;
            }

            std::string filename = entry.path().filename().string();
            
            // Only process XML files
            if (filename.find(".xml") == std::string::npos) {
                continue;
            }

            files_scanned++;
            std::string file_path = entry.path().string();

            // Parse the XML file for namespace declarations
            auto namespaces = parse_xml_file(file_path);

            // Record each namespace and its usage
            for (const auto& ns : namespaces) {
                std::string normalized_uri = normalize_uri(ns.uri);
                
                // Track prefix usage
                if (!ns.prefix.empty()) {
                    namespace_map_[normalized_uri].uri = normalized_uri;
                    manifest_.namespace_prefix_map[ns.prefix]++;
                }

                // Add file to the list of files using this namespace
                auto& usage = namespace_map_[normalized_uri];
                usage.uri = normalized_uri;

                // Check if file is already in the list
                auto it = std::find(usage.files_using_it.begin(), 
                                   usage.files_using_it.end(), 
                                   filename);
                if (it == usage.files_using_it.end()) {
                    usage.files_using_it.push_back(filename);
                }

                // Track occurrences
                usage.occurrence_per_file[filename] += ns.occurrence_count;
                usage.total_occurrences += ns.occurrence_count;
                total_occurrences += ns.occurrence_count;
            }
        }

        // Build the final manifest
        manifest_.total_files_scanned = files_scanned;
        manifest_.total_occurrences = total_occurrences;

        // Convert map to vector and sort by total occurrences (descending)
        for (auto& [uri, usage] : namespace_map_) {
            // Sort files alphabetically
            std::sort(usage.files_using_it.begin(), usage.files_using_it.end());
            manifest_.namespaces.push_back(usage);
        }

        // Sort by total occurrences (descending)
        std::sort(manifest_.namespaces.begin(), manifest_.namespaces.end(),
            [](const NamespaceUsage& a, const NamespaceUsage& b) {
                return a.total_occurrences > b.total_occurrences;
            });

        manifest_.total_unique_uris = manifest_.namespaces.size();
        manifest_.total_unique_prefixes = manifest_.namespace_prefix_map.size();

        std::string msg = "NamespaceAnalyzer: Scanned " + std::to_string(files_scanned) + 
                         " XML files, found " + std::to_string(manifest_.total_unique_uris) + 
                         " unique namespaces";
        Logger::instance().info(msg);

        return true;
    } catch (const std::exception& e) {
        error_message_ = std::string("NamespaceAnalyzer: Exception - ") + e.what();
        Logger::instance().error(error_message_);
        return false;
    }
}

std::vector<NamespaceOccurrence> NamespaceAnalyzer::parse_xml_file(const std::string& file_path) {
    std::vector<NamespaceOccurrence> result;
    
    try {
        // Read file content (limit to first 100KB for performance)
        std::ifstream file(file_path, std::ios::binary);
        if (!file.is_open()) {
            return result;
        }

        // Read limited content
        const size_t max_bytes = 102400;  // 100KB
        std::vector<char> buffer(max_bytes);
        file.read(buffer.data(), max_bytes);
        std::streamsize bytes_read = file.gcount();
        file.close();

        std::string content(buffer.data(), bytes_read);
        return extract_namespaces(content);
    } catch (const std::exception& e) {
        Logger::instance().error(std::string("NamespaceAnalyzer: Error parsing ") + 
                               file_path + ": " + e.what());
        return result;
    }
}

std::vector<NamespaceOccurrence> NamespaceAnalyzer::extract_namespaces(const std::string& content) {
    std::vector<NamespaceOccurrence> result;
    
    // Regex patterns for xmlns declarations
    // Pattern 1: xmlns="uri" (default namespace)
    std::regex xmlns_default_pattern(R"(xmlns\s*=\s*["\']([^"\']*)["\'])");
    
    // Pattern 2: xmlns:prefix="uri" (prefixed namespace)
    std::regex xmlns_prefix_pattern(R"(xmlns\s*:\s*(\w+)\s*=\s*["\']([^"\']*)["\'])");

    std::sregex_iterator default_iter(content.begin(), content.end(), xmlns_default_pattern);
    std::sregex_iterator prefix_iter(content.begin(), content.end(), xmlns_prefix_pattern);
    std::sregex_iterator end;

    // Process default namespaces
    for (; default_iter != end; ++default_iter) {
        std::string uri = (*default_iter)[1];
        
        // Check if this is already in results (don't count duplicates)
        bool found = false;
        for (auto& ns : result) {
            if (ns.uri == uri && ns.prefix.empty()) {
                ns.occurrence_count++;
                found = true;
                break;
            }
        }
        
        if (!found) {
            result.push_back({
                "",        // prefix
                uri,       // uri
                1,         // occurrence_count
                "element"  // location
            });
        }
    }

    // Process prefixed namespaces
    for (; prefix_iter != end; ++prefix_iter) {
        std::string prefix = (*prefix_iter)[1];
        std::string uri = (*prefix_iter)[2];
        
        // Check if this prefix+uri combination is already in results
        bool found = false;
        for (auto& ns : result) {
            if (ns.uri == uri && ns.prefix == prefix) {
                ns.occurrence_count++;
                found = true;
                break;
            }
        }
        
        if (!found) {
            result.push_back({
                prefix,    // prefix
                uri,       // uri
                1,         // occurrence_count
                "element"  // location
            });
        }
    }

    return result;
}

std::string NamespaceAnalyzer::normalize_uri(const std::string& uri) {
    std::string normalized = uri;
    
    // Trim whitespace
    size_t start = normalized.find_first_not_of(" \t\r\n");
    size_t end = normalized.find_last_not_of(" \t\r\n");
    
    if (start != std::string::npos && end != std::string::npos) {
        normalized = normalized.substr(start, end - start + 1);
    }
    
    // Remove trailing schema location info if present
    size_t schema_pos = normalized.find(" http://");
    if (schema_pos != std::string::npos) {
        normalized = normalized.substr(0, schema_pos);
    }
    
    return normalized;
}

bool NamespaceAnalyzer::write_manifest(const std::string& output_path) {
    try {
        nlohmann::json manifest_json;
        manifest_.to_json(manifest_json);

        std::ofstream output_file(output_path);
        if (!output_file.is_open()) {
            error_message_ = "NamespaceAnalyzer: Failed to open output file: " + output_path;
            Logger::instance().error(error_message_);
            return false;
        }

        output_file << manifest_json.dump(2);
        output_file.close();

        std::string msg = "NamespaceAnalyzer: Manifest written to " + output_path;
        Logger::instance().info(msg);
        return true;
    } catch (const std::exception& e) {
        error_message_ = std::string("NamespaceAnalyzer: Failed to write manifest - ") + e.what();
        Logger::instance().error(error_message_);
        return false;
    }
}

}
