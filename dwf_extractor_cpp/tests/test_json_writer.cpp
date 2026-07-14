#include "catch2.hpp"

#include "json_writer.h"
#include "geometry.h"

#include <nlohmann/json.hpp>
#include <string>

using namespace dwf_extractor;
using json = nlohmann::json;

// Helper function to create test document
ExtractionDocument create_test_document() {
    ExtractionDocument doc;
    doc.file_size = 1234567;
    doc.parsed = true;
    doc.status_message = "Test document";
    doc.source_path = "test_file.dwf";
    return doc;
}

TEST_CASE("JSONWriter: Create writer with document", "[json_writer]") {
    auto doc = create_test_document();
    std::vector<Section> sections;
    JsonWriter writer(doc, sections);
    REQUIRE(!writer.write().empty());
}

TEST_CASE("JSONWriter: JSON output contains metadata", "[json_writer]") {
    auto doc = create_test_document();
    std::vector<Section> sections;
    JsonWriter writer(doc, sections);
    std::string json_output = writer.write();
    auto parsed = json::parse(json_output);
    REQUIRE(parsed.contains("metadata"));
    REQUIRE(parsed["metadata"]["file_size"] == 1234567);
    REQUIRE(parsed["metadata"]["source"] == "test_file.dwf");
}

TEST_CASE("JSONWriter: write() method structure", "[json_writer]") {
    auto doc = create_test_document();
    std::vector<Section> sections;
    JsonWriter writer(doc, sections);
    std::string json_output = writer.write();
    auto parsed = json::parse(json_output);
    REQUIRE(parsed.contains("metadata"));
    REQUIRE(parsed.contains("layers"));
    REQUIRE(parsed.contains("geometry"));
    REQUIRE(parsed.contains("annotations"));
}

TEST_CASE("JSONWriter: Lines serialization", "[json_writer]") {
    auto doc = create_test_document();
    std::vector<Section> sections;
    std::vector<Line> lines;
    lines.push_back(Line(Point(0, 0), Point(10.123456, 20.234567)));
    lines.push_back(Line(Point(5, 5), Point(15, 15)));
    
    JsonWriter writer(doc, sections);
    std::string json_output = writer.write_with_geometry(
        std::vector<Layer>(),
        lines,
        std::vector<Polyline>(),
        std::vector<Polygon>(),
        std::vector<Circle>(),
        std::vector<Text>(),
        std::vector<Dimension>()
    );
    
    auto parsed = json::parse(json_output);
    REQUIRE(parsed["geometry"].size() == 2);
}

TEST_CASE("JSONWriter: Circles serialization", "[json_writer]") {
    auto doc = create_test_document();
    std::vector<Section> sections;
    std::vector<Circle> circles;
    circles.push_back(Circle(Point(10, 20), 5.123456));
    circles.push_back(Circle(Point(50, 50), 25.234567));
    
    JsonWriter writer(doc, sections);
    std::string json_output = writer.write_with_geometry(
        std::vector<Layer>(),
        std::vector<Line>(),
        std::vector<Polyline>(),
        std::vector<Polygon>(),
        circles,
        std::vector<Text>(),
        std::vector<Dimension>()
    );
    
    auto parsed = json::parse(json_output);
    REQUIRE(parsed["geometry"].size() == 2);
}

TEST_CASE("JSONWriter: Text objects serialization", "[json_writer]") {
    auto doc = create_test_document();
    std::vector<Section> sections;
    std::vector<Text> texts;
    Text text1(Point(5.123456, 10.234567), "Hello");
    text1.set_height(12.5);
    texts.push_back(text1);
    
    JsonWriter writer(doc, sections);
    std::string json_output = writer.write_with_geometry(
        std::vector<Layer>(),
        std::vector<Line>(),
        std::vector<Polyline>(),
        std::vector<Polygon>(),
        std::vector<Circle>(),
        texts,
        std::vector<Dimension>()
    );
    
    auto parsed = json::parse(json_output);
    REQUIRE(parsed["annotations"].size() == 1);
}

TEST_CASE("JSONWriter: Layers serialization", "[json_writer]") {
    auto doc = create_test_document();
    std::vector<Section> sections;
    std::vector<Layer> layers;
    Layer layer1("Layer1");
    layer1.set_color(0xFF0000);
    layer1.set_visible(true);
    layers.push_back(layer1);
    
    JsonWriter writer(doc, sections);
    std::string json_output = writer.write_with_geometry(
        layers,
        std::vector<Line>(),
        std::vector<Polyline>(),
        std::vector<Polygon>(),
        std::vector<Circle>(),
        std::vector<Text>(),
        std::vector<Dimension>()
    );
    
    auto parsed = json::parse(json_output);
    REQUIRE(parsed["layers"].size() == 1);
    REQUIRE(parsed["layers"][0]["name"] == "Layer1");
}

TEST_CASE("JSONWriter: Complete drawing with all geometry types", "[json_writer]") {
    auto doc = create_test_document();
    std::vector<Section> sections;
    
    std::vector<Layer> layers;
    layers.push_back(Layer("Objects"));
    
    std::vector<Line> lines;
    lines.push_back(Line(Point(0, 0), Point(100, 100)));
    
    std::vector<Circle> circles;
    circles.push_back(Circle(Point(50, 50), 25.123456));
    
    JsonWriter writer(doc, sections);
    std::string json_output = writer.write_with_geometry(
        layers,
        lines,
        std::vector<Polyline>(),
        std::vector<Polygon>(),
        circles,
        std::vector<Text>(),
        std::vector<Dimension>()
    );
    
    auto parsed = json::parse(json_output);
    REQUIRE(parsed["metadata"].contains("file_size"));
    REQUIRE(parsed["layers"].size() == 1);
    REQUIRE(parsed["geometry"].size() == 2);
}

TEST_CASE("JSONWriter: Valid JSON output", "[json_writer]") {
    auto doc = create_test_document();
    std::vector<Section> sections;
    JsonWriter writer(doc, sections);
    std::string json_output = writer.write();
    auto parsed = json::parse(json_output);
    REQUIRE(parsed.is_object());
}

TEST_CASE("JSONWriter: Complete metadata", "[json_writer]") {
    ExtractionDocument doc;
    doc.file_size = 999888;
    doc.parsed = false;
    doc.status_message = "Parsing in progress";
    doc.source_path = "complex_drawing.dwf";
    
    std::vector<Section> sections;
    JsonWriter writer(doc, sections);
    std::string json_output = writer.write();
    
    auto parsed = json::parse(json_output);
    REQUIRE(parsed["metadata"]["file_size"] == 999888);
    REQUIRE(parsed["metadata"]["parsed"] == false);
}
