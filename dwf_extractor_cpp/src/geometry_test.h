#include "geometry.h"
#include "json_writer.h"

#include <iostream>
#include <vector>

namespace dwf_extractor {

// Test function to demonstrate geometry JSON serialization
void test_geometry_serialization()
{
    // Create sample geometry
    std::vector<Layer> layers;
    layers.push_back(Layer("Layer_1"));
    layers[0].set_color(0xFF0000);  // Red
    layers[0].set_visible(true);

    layers.push_back(Layer("Layer_2"));
    layers[1].set_color(0x00FF00);  // Green
    layers[1].set_visible(false);

    std::vector<Line> lines;
    lines.push_back(Line(Point(0.0, 0.0), Point(10.0, 10.0)));
    lines.push_back(Line(Point(5.0, 5.0), Point(15.0, 15.0)));

    std::vector<Polyline> polylines;
    Polyline pline;
    pline.add_point(Point(0.0, 0.0));
    pline.add_point(Point(5.0, 5.0));
    pline.add_point(Point(10.0, 0.0));
    polylines.push_back(pline);

    std::vector<Polygon> polygons;
    Polygon poly;
    poly.add_point(Point(0.0, 0.0));
    poly.add_point(Point(10.0, 0.0));
    poly.add_point(Point(10.0, 10.0));
    poly.add_point(Point(0.0, 10.0));
    polygons.push_back(poly);

    std::vector<Circle> circles;
    circles.push_back(Circle(Point(5.0, 5.0), 3.5));
    circles.push_back(Circle(Point(15.0, 15.0), 2.0));

    std::vector<Text> texts;
    Text text1(Point(0.0, 0.0), "Test Label");
    text1.set_rotation(45.0);
    text1.set_height(2.5);
    text1.set_font("Arial");
    texts.push_back(text1);

    std::vector<Dimension> dimensions;
    Dimension dim(Point(0.0, 0.0), Point(10.0, 0.0));
    dim.set_value(10.0);
    dim.set_text("10.00");
    dimensions.push_back(dim);

    // Create a minimal extraction document for demonstration
    ExtractionDocument doc;
    doc.source_path = "test.dwf";
    doc.file_size = 1000;
    doc.parsed = true;
    doc.status_message = "Test geometry serialization";

    JsonWriter writer(doc);
    std::string json_output = writer.write_with_geometry(
        layers, lines, polylines, polygons, circles, texts, dimensions
    );

    std::cout << "Geometry Serialization Test Output:\n";
    std::cout << json_output << "\n";
}

}  // namespace dwf_extractor

// Note: This is an inline test function to demonstrate serialization.
// It's not called by default but can be used for validation.
