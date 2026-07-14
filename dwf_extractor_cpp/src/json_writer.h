#pragma once

#include "dwf_container.h"
#include "geometry.h"

#include <nlohmann/json.hpp>
#include <string>
#include <vector>

using json = nlohmann::json;

namespace dwf_extractor {

/// Serializes DWF extraction results to JSON format.
/// This class handles all JSON serialization, keeping the parser and geometry
/// models completely separate from JSON construction concerns.
class JsonWriter {
public:
    /// Constructs a writer for document metadata and sections.
    explicit JsonWriter(const ExtractionDocument& document);

    /// Constructs a writer for document metadata and sections.
    JsonWriter(const ExtractionDocument& document, const std::vector<Section>& sections);

    /// Generates a JSON string containing metadata and empty geometry containers.
    std::string write() const;

    /// Generates a JSON string with metadata, layers, geometry, and annotations.
    std::string write_with_geometry(
        const std::vector<Layer>& layers,
        const std::vector<Line>& lines,
        const std::vector<Polyline>& polylines,
        const std::vector<Polygon>& polygons,
        const std::vector<Circle>& circles,
        const std::vector<Text>& texts,
        const std::vector<Dimension>& dimensions
    ) const;

private:
    /// Builds the JSON metadata object from document and sections.
    json build_metadata_json() const;

    /// Converts a Point to JSON.
    static json point_to_json(const Point& point);

    /// Converts a BoundingBox to JSON.
    static json bounding_box_to_json(const BoundingBox& bbox);

    /// Converts a Layer to JSON.
    static json layer_to_json(const Layer& layer);

    /// Converts a Line to JSON.
    static json line_to_json(const Line& line);

    /// Converts a Polyline to JSON.
    static json polyline_to_json(const Polyline& polyline);

    /// Converts a Polygon to JSON.
    static json polygon_to_json(const Polygon& polygon);

    /// Converts a Circle to JSON.
    static json circle_to_json(const Circle& circle);

    /// Converts Text to JSON.
    static json text_to_json(const Text& text);

    /// Converts a Dimension to JSON.
    static json dimension_to_json(const Dimension& dimension);

    const ExtractionDocument& document_;
    const std::vector<Section>* sections_ = nullptr;
};

}  // namespace dwf_extractor
