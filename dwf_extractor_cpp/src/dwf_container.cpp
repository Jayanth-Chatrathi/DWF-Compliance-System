#include "dwf_container.h"

#include "binary_reader.h"
#include "logger.h"

#include <algorithm>
#include <cstring>
#include <filesystem>
#include <sstream>

namespace dwf_extractor {

Section::Section(std::string name, std::uint64_t offset, std::uint64_t length, std::string type)
    : name_(std::move(name)), offset_(offset), length_(length), type_(std::move(type))
{
}

const std::string& Section::name() const
{
    return name_;
}

std::uint64_t Section::offset() const
{
    return offset_;
}

std::uint64_t Section::length() const
{
    return length_;
}

const std::string& Section::type() const
{
    return type_;
}

DwfContainer::DwfContainer(std::filesystem::path path) : path_(std::move(path)) {}

bool DwfContainer::load()
{
    document_ = {};
    document_.source_path = path_;
    sections_.clear();
    file_data_.clear();
    error_message_.clear();

    if (path_.empty()) {
        error_message_ = "No input path was supplied.";
        Logger::instance().error(error_message_);
        return false;
    }

    if (!std::filesystem::exists(path_) || !std::filesystem::is_regular_file(path_)) {
        error_message_ = "Input file does not exist or is not a regular file.";
        Logger::instance().error(error_message_);
        return false;
    }

    document_.file_size = std::filesystem::file_size(path_);
    
    std::ostringstream log_msg;
    log_msg << "Loading DWF container: " << path_.filename().string()
            << " (size: " << document_.file_size << " bytes)";
    Logger::instance().info(log_msg.str());

    BinaryReader reader(path_);
    if (!reader.open()) {
        error_message_ = "Failed to open file: " + reader.error_message();
        Logger::instance().error(error_message_);
        return false;
    }

    file_data_ = reader.bytes();

    if (!validate_dwf_signature()) {
        error_message_ = "File does not appear to be a valid DWF container.";
        Logger::instance().error(error_message_);
        return false;
    }

    if (!discover_sections()) {
        error_message_ = "Failed to discover sections in container.";
        Logger::instance().error(error_message_);
        return false;
    }

    document_.parsed = true;
    document_.status_message = "Container loaded with " + std::to_string(sections_.size()) + " section(s) discovered.";
    Logger::instance().info(document_.status_message);
    error_message_.clear();
    return true;
}

bool DwfContainer::validate_dwf_signature()
{
    if (file_data_.size() < 4) {
        error_message_ = "File is too small to contain a valid DWF signature.";
        return false;
    }

    // Check for DWF signature formats:
    // 1. Classic binary DWF: "DWF" followed by format indicator (0x44 0x57 0x46)
    if (file_data_[0] == 0x44 && file_data_[1] == 0x57 && file_data_[2] == 0x46) {
        // Valid binary DWF signature found
        return true;
    }

    // 2. DWFx format (XML-based): Starts with "(DWF V..." text header followed by ZIP
    // First byte should be '(' (0x28) for DWFx
    if (file_data_[0] == 0x28 &&  // (
        file_data_.size() >= 12 &&
        file_data_[1] == 0x44 &&  // D
        file_data_[2] == 0x57 &&  // W
        file_data_[3] == 0x46) {   // F
        // Likely DWFx format - look for ZIP header further in the file
        for (size_t i = 0; i + 1 < file_data_.size(); ++i) {
            if (file_data_[i] == 0x50 && file_data_[i + 1] == 0x4B) {
                // Found ZIP signature, this is DWFx
                return true;
            }
        }
    }

    // 3. ZIP-based container (DWFx format starting directly with ZIP)
    if (file_data_[0] == 0x50 && file_data_[1] == 0x4B) {
        // ZIP-based container signature found
        return true;
    }

    // Unknown or unsupported format
    return false;
}

bool DwfContainer::discover_sections()
{
    sections_.clear();

    if (file_data_.empty()) {
        error_message_ = "File data is empty.";
        Logger::instance().error(error_message_);
        return false;
    }

    // Check if this is a DWFx format file (starts with "(DWF V..." followed by ZIP)
    if (file_data_[0] == 0x28 &&  // (
        file_data_.size() >= 12 &&
        file_data_[1] == 0x44 &&  // D
        file_data_[2] == 0x57 &&  // W
        file_data_[3] == 0x46) {   // F
        // DWFx format: Extract the text header and find ZIP data
        Logger::instance().info("DWFx format detected (text header + ZIP archive)");
        sections_.emplace_back("DWFx_Header", 0, 12, "TextHeader");
        
        // Extract and store raw bytes for this section
        if (file_data_.size() >= 12) {
            sections_.back().set_data(std::vector<std::uint8_t>(
                file_data_.begin(), file_data_.begin() + 12));
        }
        Logger::instance().debug("Added section: DWFx_Header (offset: 0, length: 12)");

        // Find the ZIP archive within the file
        for (size_t i = 0; i + 1 < file_data_.size(); ++i) {
            if (file_data_[i] == 0x50 && file_data_[i + 1] == 0x4B) {
                // Found ZIP signature at offset i
                std::uint64_t zip_length = file_data_.size() - i;
                sections_.emplace_back("DWFx_Archive", i, zip_length, "ZIP_Container");
                
                // Extract and store raw bytes for this section
                if (i + zip_length <= file_data_.size()) {
                    sections_.back().set_data(std::vector<std::uint8_t>(
                        file_data_.begin() + i, file_data_.end()));
                }
                
                std::ostringstream msg;
                msg << "Added section: DWFx_Archive (offset: " << i << ", length: " << zip_length << ")";
                Logger::instance().debug(msg.str());
                break;
            }
        }

        return true;
    }

    // For classic DWF binary format (starts with 0x44 0x57 0x46 "DWF")
    if (file_data_[0] == 0x44 && file_data_[1] == 0x57 && file_data_[2] == 0x46) {
        Logger::instance().info("Binary DWF format detected");
        
        // DWF binary format typically has a header followed by sections
        // Since we don't have full format documentation, we'll create placeholder sections
        // based on expected structure markers

        // Add a placeholder section for the entire file content
        sections_.emplace_back("DWF_Container", 0, file_data_.size(), "Container");
        sections_.back().set_data(file_data_);  // Store entire file as section data
        Logger::instance().debug("Added section: DWF_Container (entire file)");

        // Try to find recognizable markers for common section types
        // We search for ASCII strings that might indicate section boundaries
        // This is a heuristic approach without relying on undocumented binary structures

        std::vector<std::string> section_markers = {
            "DefinedObjects",
            "SectionDefinition",
            "ObjectStreamData",
            "Metadata",
            "Signature",
        };

        for (const auto& marker : section_markers) {
            // Search for the marker string in the file
            size_t pos = 0;
            while (pos < file_data_.size()) {
                auto it = std::search(
                    file_data_.begin() + pos,
                    file_data_.end(),
                    marker.begin(),
                    marker.end()
                );

                if (it != file_data_.end()) {
                    std::uint64_t offset = std::distance(file_data_.begin(), it);
                    // We don't know the exact length without parsing the format,
                    // so we use a conservative placeholder
                    std::uint64_t length = std::min(static_cast<std::uint64_t>(4096), 
                                                     static_cast<std::uint64_t>(file_data_.size()) - offset);
                    sections_.emplace_back(marker, offset, length, "Discovered");
                    
                    // Extract and store raw bytes for this section
                    if (offset + length <= file_data_.size()) {
                        sections_.back().set_data(std::vector<std::uint8_t>(
                            file_data_.begin() + offset, file_data_.begin() + offset + length));
                    }
                    
                    std::ostringstream msg;
                    msg << "Found marker: " << marker << " at offset " << offset;
                    Logger::instance().debug(msg.str());
                    
                    pos = offset + marker.length();
                } else {
                    break;
                }
            }
        }

        return true;
    }

    // For ZIP-based DWFx format (starts with 0x50 0x4B "PK")
    if (file_data_[0] == 0x50 && file_data_[1] == 0x4B) {
        Logger::instance().info("ZIP-based DWFx format detected");
        
        // ZIP format: We'll just report the file as a single ZIP archive section
        // Full ZIP parsing is beyond the scope without external libraries
        sections_.emplace_back("DWFx_Archive", 0, file_data_.size(), "ZIP_Container");
        sections_.back().set_data(file_data_);  // Store entire file as section data
        Logger::instance().debug("Added section: DWFx_Archive (ZIP container)");
        return true;
    }

    return false;
}

bool DwfContainer::is_loaded() const
{
    return document_.parsed;
}

const ExtractionDocument& DwfContainer::document() const
{
    return document_;
}

const std::string& DwfContainer::error_message() const
{
    return error_message_;
}

const std::vector<Section>& DwfContainer::sections() const
{
    return sections_;
}

const std::filesystem::path& DwfContainer::path() const
{
    return path_;
}

std::uint64_t DwfContainer::file_size() const
{
    return document_.file_size;
}

}  // namespace dwf_extractor

