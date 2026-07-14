#include "json_writer.h"

namespace dwf_extractor {

JsonWriter::JsonWriter(const ExtractionDocument& document)
    : document_(document), sections_(nullptr)
{
}

JsonWriter::JsonWriter(const ExtractionDocument& document, const std::vector<Section>& sections)
    : document_(document), sections_(&sections)
{
}

json JsonWriter::build_metadata_json() const
{
    json metadata;
    metadata["source"] = document_.source_path.string();
    metadata["file_size"] = document_.file_size;
    metadata["parsed"] = document_.parsed;
    metadata["status"] = document_.status_message;

    // Add sections if available
    if (sections_ && !sections_->empty()) {
        json sections_array = json::array();
        for (const auto& section : *sections_) {
            json section_obj;
            section_obj["name"] = section.name();
            section_obj["offset"] = section.offset();
            section_obj["length"] = section.length();
            section_obj["type"] = section.type();
            sections_array.push_back(section_obj);
        }
        metadata["sections"] = sections_array;
    }

    return metadata;
}

json JsonWriter::point_to_json(const Point& point)
{
    json obj;
    obj["x"] = point.x();
    obj["y"] = point.y();
    return obj;
}

json JsonWriter::bounding_box_to_json(const BoundingBox& bbox)
{
    json obj;
    obj["min"] = point_to_json(bbox.min());
    obj["max"] = point_to_json(bbox.max());
    obj["width"] = bbox.width();
    obj["height"] = bbox.height();
    return obj;
}

json JsonWriter::layer_to_json(const Layer& layer)
{
    json obj;
    obj["name"] = layer.name();

    if (layer.color().has_value()) {
        obj["color"] = layer.color().value();
    }

    if (layer.visible().has_value()) {
        obj["visible"] = layer.visible().value();
    }

    return obj;
}

json JsonWriter::line_to_json(const Line& line)
{
    json obj;
    obj["type"] = "line";
    obj["start"] = point_to_json(line.start());
    obj["end"] = point_to_json(line.end());
    return obj;
}

json JsonWriter::polyline_to_json(const Polyline& polyline)
{
    json obj;
    obj["type"] = "polyline";
    json points_array = json::array();
    for (const auto& point : polyline.points()) {
        points_array.push_back(point_to_json(point));
    }
    obj["points"] = points_array;
    return obj;
}

json JsonWriter::polygon_to_json(const Polygon& polygon)
{
    json obj;
    obj["type"] = "polygon";
    json points_array = json::array();
    for (const auto& point : polygon.points()) {
        points_array.push_back(point_to_json(point));
    }
    obj["points"] = points_array;
    return obj;
}

json JsonWriter::circle_to_json(const Circle& circle)
{
    json obj;
    obj["type"] = "circle";
    obj["center"] = point_to_json(circle.center());
    obj["radius"] = circle.radius();
    return obj;
}

json JsonWriter::text_to_json(const Text& text)
{
    json obj;
    obj["type"] = "text";
    obj["position"] = point_to_json(text.position());
    obj["content"] = text.content();

    if (text.rotation().has_value()) {
        obj["rotation"] = text.rotation().value();
    }

    if (text.height().has_value()) {
        obj["height"] = text.height().value();
    }

    if (text.font().has_value()) {
        obj["font"] = text.font().value();
    }

    return obj;
}

json JsonWriter::dimension_to_json(const Dimension& dimension)
{
    json obj;
    obj["type"] = "dimension";
    obj["start"] = point_to_json(dimension.start());
    obj["end"] = point_to_json(dimension.end());

    if (dimension.value().has_value()) {
        obj["value"] = dimension.value().value();
    }

    if (dimension.text().has_value()) {
        obj["text"] = dimension.text().value();
    }

    return obj;
}

std::string JsonWriter::write() const
{
    json root;
    root["metadata"] = build_metadata_json();
    root["layers"] = json::array();
    root["geometry"] = json::array();
    root["annotations"] = json::array();

    return root.dump(2);  // Pretty-print with 2-space indentation
}

std::string JsonWriter::write_with_geometry(
    const std::vector<Layer>& layers,
    const std::vector<Line>& lines,
    const std::vector<Polyline>& polylines,
    const std::vector<Polygon>& polygons,
    const std::vector<Circle>& circles,
    const std::vector<Text>& texts,
    const std::vector<Dimension>& dimensions) const
{
    json root;
    root["metadata"] = build_metadata_json();

    // Serialize layers
    json layers_array = json::array();
    for (const auto& layer : layers) {
        layers_array.push_back(layer_to_json(layer));
    }
    root["layers"] = layers_array;

    // Serialize all geometry types into a single geometry array
    json geometry_array = json::array();

    for (const auto& line : lines) {
        geometry_array.push_back(line_to_json(line));
    }

    for (const auto& polyline : polylines) {
        geometry_array.push_back(polyline_to_json(polyline));
    }

    for (const auto& polygon : polygons) {
        geometry_array.push_back(polygon_to_json(polygon));
    }

    for (const auto& circle : circles) {
        geometry_array.push_back(circle_to_json(circle));
    }

    root["geometry"] = geometry_array;

    // Serialize annotations (text and dimensions)
    json annotations_array = json::array();

    for (const auto& text : texts) {
        annotations_array.push_back(text_to_json(text));
    }

    for (const auto& dimension : dimensions) {
        annotations_array.push_back(dimension_to_json(dimension));
    }

    root["annotations"] = annotations_array;

    return root.dump(2);  // Pretty-print with 2-space indentation
}

}  // namespace dwf_extractor
