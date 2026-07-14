#include "catch2.hpp"

#include "geometry.h"
#include <nlohmann/json.hpp>
#include <cmath>

using namespace dwf_extractor;
using json = nlohmann::json;

inline bool almost_equal(double a, double b, double tolerance = 0.0001) {
    return std::abs(a - b) <= tolerance;
}

TEST_CASE("Geometry: Point construction and getters", "[geometry]") {
    Point p(1.5, 2.5);
    REQUIRE(almost_equal(p.x(), 1.5));
    REQUIRE(almost_equal(p.y(), 2.5));
}

TEST_CASE("Geometry: Point JSON serialization", "[geometry]") {
    Point p(1.5, 2.5);
    auto j = p.to_json();
    REQUIRE(j.contains("x"));
    REQUIRE(j.contains("y"));
    REQUIRE(almost_equal(j["x"].get<double>(), 1.5));
    REQUIRE(almost_equal(j["y"].get<double>(), 2.5));
}

TEST_CASE("Geometry: BoundingBox creation", "[geometry]") {
    BoundingBox bbox;
    bbox.set_min_x(0.0);
    bbox.set_min_y(0.0);
    bbox.set_max_x(100.0);
    bbox.set_max_y(100.0);
    REQUIRE(almost_equal(bbox.width(), 100.0));
    REQUIRE(almost_equal(bbox.height(), 100.0));
}

TEST_CASE("Geometry: Line construction", "[geometry]") {
    Line line(Point(0, 0), Point(10, 10));
    REQUIRE(almost_equal(line.x1(), 0.0));
    REQUIRE(almost_equal(line.y1(), 0.0));
    REQUIRE(almost_equal(line.x2(), 10.0));
    REQUIRE(almost_equal(line.y2(), 10.0));
}

TEST_CASE("Geometry: Polyline with multiple points", "[geometry]") {
    Polyline poly;
    poly.add_point(Point(0, 0));
    poly.add_point(Point(10, 0));
    poly.add_point(Point(10, 10));
    
    auto j = poly.to_json();
    REQUIRE(j["type"] == "polyline");
    REQUIRE(j["points"].size() == 3);
}

TEST_CASE("Geometry: Polygon with points", "[geometry]") {
    Polygon poly;
    poly.add_point(Point(0, 0));
    poly.add_point(Point(10, 0));
    poly.add_point(Point(5, 10));
    
    auto j = poly.to_json();
    REQUIRE(j["type"] == "polygon");
    REQUIRE(j["points"].size() == 3);
}

TEST_CASE("Geometry: Circle with center and radius", "[geometry]") {
    Circle circle(Point(10, 20), 5.0);
    REQUIRE(almost_equal(circle.center_x(), 10.0));
    REQUIRE(almost_equal(circle.center_y(), 20.0));
    REQUIRE(almost_equal(circle.radius(), 5.0));
}

TEST_CASE("Geometry: Circle JSON serialization", "[geometry]") {
    Circle circle(Point(10.123456, 20.234567), 5.345678);
    auto j = circle.to_json();
    REQUIRE(j["type"] == "circle");
    REQUIRE(j.contains("center"));
    REQUIRE(j.contains("radius"));
}

TEST_CASE("Geometry: Text with content", "[geometry]") {
    Text text(Point(5, 10), "Sample text");
    REQUIRE(text.content() == "Sample text");
    REQUIRE(almost_equal(text.x(), 5.0));
    REQUIRE(almost_equal(text.y(), 10.0));
}

TEST_CASE("Geometry: Text optional properties", "[geometry]") {
    Text text(Point(5, 10), "Test");
    text.set_height(12.5);
    text.set_font("Arial");
    
    REQUIRE(text.height().has_value());
    REQUIRE(almost_equal(text.height().value(), 12.5));
    REQUIRE(text.font().has_value());
    REQUIRE(text.font().value() == "Arial");
}

TEST_CASE("Geometry: Layer construction", "[geometry]") {
    Layer layer("Layer1");
    REQUIRE(layer.name() == "Layer1");
}

TEST_CASE("Geometry: Layer JSON serialization", "[geometry]") {
    Layer layer("TestLayer");
    layer.set_visible(true);
    
    auto j = layer.to_json();
    REQUIRE(j["name"] == "TestLayer");
}

TEST_CASE("Geometry: Dimension with points", "[geometry]") {
    Dimension dim(Point(0, 0), Point(100, 0));
    dim.set_value(100.0);
    dim.set_text("100.0");
    
    REQUIRE(dim.value().has_value());
    REQUIRE(almost_equal(dim.value().value(), 100.0));
    REQUIRE(dim.text().value() == "100.0");
}

TEST_CASE("Geometry: Dimension JSON serialization", "[geometry]") {
    Dimension dim(Point(10.123456, 20.234567), Point(60.123456, 70.234567));
    dim.set_value(50.345678);
    dim.set_text("50.35");
    
    auto j = dim.to_json();
    REQUIRE(j["type"] == "dimension");
    REQUIRE(j.contains("value"));
    REQUIRE(j.contains("text"));
}

TEST_CASE("Geometry: JSON precision for floating point", "[geometry]") {
    Point p(1.123456789, 2.987654321);
    auto j = p.to_json();
    
    REQUIRE(almost_equal(j["x"].get<double>(), 1.123457, 0.000001));
    REQUIRE(almost_equal(j["y"].get<double>(), 2.987654, 0.000001));
}

TEST_CASE("Geometry: Multiple geometry objects collection", "[geometry]") {
    std::vector<Line> lines;
    lines.push_back(Line(Point(0, 0), Point(10, 10)));
    lines.push_back(Line(Point(20, 20), Point(30, 30)));
    
    std::vector<Circle> circles;
    circles.push_back(Circle(Point(5, 5), 2.5));
    
    REQUIRE(lines.size() == 2);
    REQUIRE(circles.size() == 1);
}
