#include "catch2.hpp"

#include "geometry.h"

#include <nlohmann/json.hpp>
#include <cmath>

using namespace dwf_extractor;
using json = nlohmann::json;

// Helper for floating point comparison
inline bool almost_equal(double a, double b, double tolerance = 0.0001) {
    return std::abs(a - b) <= tolerance;
}

TEST_CASE("Geometry: Point", "[geometry]") {
    SECTION("Point construction and getters") {
        Point p(10.5, 20.3);
        REQUIRE(almost_equal(p.x(), 10.5));
        REQUIRE(almost_equal(p.y(), 20.3));
    }
    
    SECTION("Point setters") {
        Point p;
        p.set_x(5.0);
        p.set_y(15.0);
        REQUIRE(almost_equal(p.x(), 5.0));
        REQUIRE(almost_equal(p.y(), 15.0));
    }
    
    SECTION("Point JSON serialization") {
        Point p(1.234567, 2.345678);
        auto j = p.to_json();
        REQUIRE(j.contains("x"));
        REQUIRE(j.contains("y"));
        REQUIRE(almost_equal(j["x"].get<double>(), 1.234567));
        REQUIRE(almost_equal(j["y"].get<double>(), 2.345678));
    }
}

TEST_CASE("Geometry: BoundingBox", "[geometry]") {
    SECTION("BoundingBox construction") {
        Point min(0, 0);
        Point max(100, 100);
        BoundingBox bb(min, max);
        REQUIRE(almost_equal(bb.min().x(), 0.0));
        REQUIRE(almost_equal(bb.max().x(), 100.0));
    }
    
    SECTION("BoundingBox width and height") {
        Point min(10, 20);
        Point max(110, 120);
        BoundingBox bb(min, max);
        REQUIRE(almost_equal(bb.width(), 100.0));
        REQUIRE(almost_equal(bb.height(), 100.0));
    }
    
    SECTION("BoundingBox setters") {
        BoundingBox bb;
        bb.set_min(Point(5, 10));
        bb.set_max(Point(55, 60));
        REQUIRE(almost_equal(bb.width(), 50.0));
        REQUIRE(almost_equal(bb.height(), 50.0));
    }
    
    SECTION("BoundingBox JSON serialization") {
        Point min(0.123456, 1.234567);
        Point max(10.234567, 11.345678);
        BoundingBox bb(min, max);
        auto j = bb.to_json();
        REQUIRE(j.contains("min"));
        REQUIRE(j.contains("max"));
        REQUIRE(j.contains("width"));
        REQUIRE(j.contains("height"));
        REQUIRE(almost_equal(j["width"].get<double>(), 10.111111, 0.001));
    }
}

TEST_CASE("Geometry: Line", "[geometry]") {
    SECTION("Line construction") {
        Point start(0, 0);
        Point end(10, 10);
        Line line(start, end);
        REQUIRE(almost_equal(line.start().x(), 0.0));
        REQUIRE(almost_equal(line.end().x(), 10.0));
    }
    
    SECTION("Line setters") {
        Line line;
        line.set_start(Point(1, 2));
        line.set_end(Point(3, 4));
        REQUIRE(almost_equal(line.start().x(), 1.0));
        REQUIRE(almost_equal(line.end().y(), 4.0));
    }
    
    SECTION("Line JSON serialization") {
        Line line(Point(0, 0), Point(5.123456, 10.234567));
        auto j = line.to_json();
        REQUIRE(j.contains("type"));
        REQUIRE(j["type"] == "line");
        REQUIRE(j.contains("start"));
        REQUIRE(j.contains("end"));
        REQUIRE(almost_equal(j["end"]["x"].get<double>(), 5.123456));
    }
}

TEST_CASE("Geometry: Polyline", "[geometry]") {
    SECTION("Polyline construction and operations") {
        Polyline poly;
        REQUIRE(poly.point_count() == 0);
        
        poly.add_point(Point(0, 0));
        poly.add_point(Point(10, 0));
        poly.add_point(Point(10, 10));
        
        REQUIRE(poly.point_count() == 3);
        REQUIRE(almost_equal(poly.points()[1].x(), 10.0));
    }
    
    SECTION("Polyline clear") {
        Polyline poly;
        poly.add_point(Point(0, 0));
        poly.add_point(Point(10, 10));
        REQUIRE(poly.point_count() == 2);
        
        poly.clear();
        REQUIRE(poly.point_count() == 0);
    }
    
    SECTION("Polyline JSON serialization") {
        Polyline poly;
        poly.add_point(Point(0, 0));
        poly.add_point(Point(5.123456, 5.234567));
        poly.add_point(Point(10, 0));
        
        auto j = poly.to_json();
        REQUIRE(j["type"] == "polyline");
        REQUIRE(j["points"].is_array());
        REQUIRE(j["points"].size() == 3);
        REQUIRE(almost_equal(j["points"][1]["x"].get<double>(), 5.123456));
    }
}

TEST_CASE("Geometry: Polygon", "[geometry]") {
    SECTION("Polygon construction") {
        Polygon poly;
        poly.add_point(Point(0, 0));
        poly.add_point(Point(10, 0));
        poly.add_point(Point(5, 10));
        
        REQUIRE(poly.point_count() == 3);
    }
    
    SECTION("Polygon JSON serialization") {
        Polygon poly;
        poly.add_point(Point(0, 0));
        poly.add_point(Point(10.234567, 0));
        poly.add_point(Point(5.123456, 10));
        
        auto j = poly.to_json();
        REQUIRE(j["type"] == "polygon");
        REQUIRE(j["points"].size() == 3);
    }
}

TEST_CASE("Geometry: Circle", "[geometry]") {
    SECTION("Circle construction") {
        Point center(50, 50);
        Circle circle(center, 25.5);
        REQUIRE(almost_equal(circle.center().x(), 50.0));
        REQUIRE(almost_equal(circle.radius(), 25.5));
    }
    
    SECTION("Circle setters") {
        Circle circle;
        circle.set_center(Point(10, 20));
        circle.set_radius(15.123456);
        REQUIRE(almost_equal(circle.center().y(), 20.0));
        REQUIRE(almost_equal(circle.radius(), 15.123456));
    }
    
    SECTION("Circle JSON serialization") {
        Circle circle(Point(5.123456, 10.234567), 3.456789);
        auto j = circle.to_json();
        REQUIRE(j["type"] == "circle");
        REQUIRE(j.contains("center"));
        REQUIRE(j.contains("radius"));
        REQUIRE(almost_equal(j["radius"].get<double>(), 3.456789));
    }
}

TEST_CASE("Geometry: Text", "[geometry]") {
    SECTION("Text construction with defaults") {
        Point pos(10, 20);
        Text text(pos, "Hello World");
        REQUIRE(text.content() == "Hello World");
        REQUIRE(almost_equal(text.position().x(), 10.0));
    }
    
    SECTION("Text optional properties") {
        Point pos(0, 0);
        Text text(pos, "Test");
        
        REQUIRE_FALSE(text.rotation().has_value());
        REQUIRE_FALSE(text.height().has_value());
        REQUIRE_FALSE(text.font().has_value());
        
        text.set_rotation(45.5);
        text.set_height(12.345);
        text.set_font("Arial");
        
        REQUIRE(text.rotation().has_value());
        REQUIRE(almost_equal(text.rotation().value(), 45.5));
        REQUIRE(almost_equal(text.height().value(), 12.345));
        REQUIRE(text.font().value() == "Arial");
    }
    
    SECTION("Text JSON with optional fields") {
        Text text(Point(1.123456, 2.234567), "Test");
        text.set_rotation(30.123456);
        text.set_height(14.567890);
        
        auto j = text.to_json();
        REQUIRE(j["type"] == "text");
        REQUIRE(j["content"] == "Test");
        REQUIRE(j.contains("rotation"));
        REQUIRE(j.contains("height"));
        REQUIRE(almost_equal(j["rotation"].get<double>(), 30.123456));
    }
    
    SECTION("Text JSON without optional fields") {
        Text text(Point(0, 0), "Simple");
        auto j = text.to_json();
        REQUIRE(j.contains("content"));
        REQUIRE_FALSE(j.contains("rotation"));
        REQUIRE_FALSE(j.contains("font"));
    }
}

TEST_CASE("Geometry: Layer", "[geometry]") {
    SECTION("Layer construction") {
        Layer layer("Layer1");
        REQUIRE(layer.name() == "Layer1");
        REQUIRE_FALSE(layer.color().has_value());
        REQUIRE_FALSE(layer.visible().has_value());
    }
    
    SECTION("Layer with properties") {
        Layer layer("Objects");
        layer.set_color("FF0000");
        layer.set_visible(true);
        
        REQUIRE(layer.color().value() == "FF0000");
        REQUIRE(layer.visible().value() == true);
    }
    
    SECTION("Layer JSON serialization") {
        Layer layer("Construction");
        layer.set_color("00FF00");
        layer.set_visible(false);
        
        auto j = layer.to_json();
        REQUIRE(j["name"] == "Construction");
        REQUIRE(j.contains("color"));
        REQUIRE(j.contains("visible"));
        REQUIRE(j["color"] == "00FF00");
        REQUIRE(j["visible"] == false);
    }
}

TEST_CASE("Geometry: Dimension", "[geometry]") {
    SECTION("Dimension construction") {
        Dimension dim(Point(0, 0), Point(100, 0));
        REQUIRE(almost_equal(dim.start().x(), 0.0));
        REQUIRE(almost_equal(dim.end().x(), 100.0));
    }
    
    SECTION("Dimension with optional properties") {
        Dimension dim(Point(0, 0), Point(50, 50));
        dim.set_value(70.123456);
        dim.set_text("70.12");
        
        REQUIRE(dim.value().has_value());
        REQUIRE(almost_equal(dim.value().value(), 70.123456));
        REQUIRE(dim.text().value() == "70.12");
    }
    
    SECTION("Dimension JSON serialization") {
        Dimension dim(Point(10, 20), Point(60.123456, 70.234567));
        dim.set_value(50.345678);
        dim.set_text("50.35");
        
        auto j = dim.to_json();
        REQUIRE(j["type"] == "dimension");
        REQUIRE(j.contains("start"));
        REQUIRE(j.contains("end"));
        REQUIRE(j.contains("value"));
        REQUIRE(j.contains("text"));
        REQUIRE(almost_equal(j["value"].get<double>(), 50.345678));
    }
}

TEST_CASE("Geometry: Precision", "[geometry]") {
    SECTION("JSON precision for floating point") {
        Point p(1.123456789, 2.987654321);
        auto j = p.to_json();
        
        // JSON should round to 6 decimal places
        REQUIRE(almost_equal(j["x"].get<double>(), 1.123457, 0.000001));
        REQUIRE(almost_equal(j["y"].get<double>(), 2.987654, 0.000001));
    }
}

TEST_CASE("Geometry: Collection Operations", "[geometry]") {
    SECTION("Multiple geometry objects") {
        std::vector<Line> lines;
        lines.push_back(Line(Point(0, 0), Point(10, 10)));
        lines.push_back(Line(Point(20, 20), Point(30, 30)));
        
        std::vector<Circle> circles;
        circles.push_back(Circle(Point(50, 50), 25.0));
        circles.push_back(Circle(Point(100, 100), 50.123456));
        
        REQUIRE(lines.size() == 2);
        REQUIRE(circles.size() == 2);
        REQUIRE(almost_equal(circles[1].radius(), 50.123456));
    }
}
