#pragma once

#include "geometry.h"

#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <vector>

namespace dwf_extractor {

/// Represents a single section within a DWF container.
class Section {
public:
    /// Constructs a section with the supplied metadata.
    Section(std::string name, std::uint64_t offset, std::uint64_t length, std::string type);

    /// Returns the human-readable name of this section.
    const std::string& name() const;

    /// Returns the byte offset from the start of the file where this section begins.
    std::uint64_t offset() const;

    /// Returns the size of this section in bytes.
    std::uint64_t length() const;

    /// Returns the section type (e.g., "DefinedObjects", "SectionDefinition", "Metadata").
    const std::string& type() const;
    
    /// Returns the raw byte data for this section (if available).
    const std::vector<std::uint8_t>& data() const { return data_; }
    
    /// Sets the raw byte data for this section (for parsing opcodes, etc.).
    void set_data(std::vector<std::uint8_t> raw_data) { data_ = std::move(raw_data); }

private:
    std::string name_;
    std::uint64_t offset_ = 0;
    std::uint64_t length_ = 0;
    std::string type_;
    std::vector<std::uint8_t> data_;  // Raw section bytes
};

struct ExtractedObject {
    std::string id;
    std::string type;
    std::string layer;
    BoundingBox bounds;
    std::vector<Point> points;
    std::optional<std::string> text;
};

struct ExtractionDocument {
    std::filesystem::path source_path;
    std::uint64_t file_size = 0;
    bool parsed = false;
    std::string status_message;
    std::vector<ExtractedObject> objects;
    std::vector<std::string> layers;
    std::vector<std::string> annotations;
};

class DwfContainer {
public:
    /// Constructs a container reader for the supplied file path.
    explicit DwfContainer(std::filesystem::path path = {});

    /// Opens the file, validates it as a DWF container, reads it into memory, and discovers sections.
    bool load();

    /// Returns true if the file has been successfully opened and read.
    bool is_loaded() const;

    /// Returns the extracted document metadata and results.
    const ExtractionDocument& document() const;

    /// Returns the last error message emitted by the container.
    const std::string& error_message() const;

    /// Returns the list of sections discovered in the container.
    const std::vector<Section>& sections() const;

    /// Returns the file path associated with this container.
    const std::filesystem::path& path() const;

    /// Returns the total file size in bytes.
    std::uint64_t file_size() const;

private:
    /// Validates the DWF file signature and structure.
    bool validate_dwf_signature();

    /// Attempts to discover sections within the container.
    bool discover_sections();

    std::filesystem::path path_;
    ExtractionDocument document_;
    std::string error_message_;
    std::vector<Section> sections_;
    std::vector<std::uint8_t> file_data_;
};

}  // namespace dwf_extractor
