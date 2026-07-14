#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

namespace dwf_extractor {

/// 2D point in Cartesian coordinate space.
class Point {
public:
    /// Constructs a point at the origin (0, 0).
    Point() = default;

    /// Constructs a point with the supplied coordinates.
    explicit Point(double x, double y);

    /// Returns the x-coordinate.
    double x() const;

    /// Returns the y-coordinate.
    double y() const;

    /// Sets the x-coordinate.
    void set_x(double x);

    /// Sets the y-coordinate.
    void set_y(double y);

    /// Serializes this point to JSON format: { "x": <x>, "y": <y> }
    std::string to_json() const;

private:
    double x_ = 0.0;
    double y_ = 0.0;
};

/// Axis-aligned bounding box defined by minimum and maximum points.
class BoundingBox {
public:
    /// Constructs an empty/uninitialized bounding box.
    BoundingBox() = default;

    /// Constructs a bounding box from minimum and maximum points.
    explicit BoundingBox(const Point& min, const Point& max);

    /// Returns the minimum corner of the box.
    const Point& min() const;

    /// Returns the maximum corner of the box.
    const Point& max() const;

    /// Sets the minimum corner of the box.
    void set_min(const Point& min);

    /// Sets the maximum corner of the box.
    void set_max(const Point& max);

    /// Returns the width of the bounding box.
    double width() const;

    /// Returns the height of the bounding box.
    double height() const;

    /// Serializes this bounding box to JSON format: { "min": {...}, "max": {...} }
    std::string to_json() const;

private:
    Point min_;
    Point max_;
};

/// A line segment connecting two points.
class Line {
public:
    /// Constructs a line from start to end.
    explicit Line(const Point& start, const Point& end);

    /// Returns the start point of the line.
    const Point& start() const;

    /// Returns the end point of the line.
    const Point& end() const;

    /// Sets the start point.
    void set_start(const Point& start);

    /// Sets the end point.
    void set_end(const Point& end);

    /// Serializes this line to JSON format: { "start": {...}, "end": {...} }
    std::string to_json() const;

private:
    Point start_;
    Point end_;
};

/// A connected sequence of line segments.
class Polyline {
public:
    /// Constructs an empty polyline.
    Polyline() = default;

    /// Constructs a polyline from an array of points.
    explicit Polyline(std::vector<Point> points);

    /// Returns the points that define this polyline.
    const std::vector<Point>& points() const;

    /// Adds a point to the end of the polyline.
    void add_point(const Point& point);

    /// Clears all points from the polyline.
    void clear();

    /// Returns the number of points in the polyline.
    size_t point_count() const;

    /// Serializes this polyline to JSON format: { "points": [{...}, {...}, ...] }
    std::string to_json() const;

private:
    std::vector<Point> points_;
};

/// A closed polygon (implicitly closed, last point connects to first).
class Polygon {
public:
    /// Constructs an empty polygon.
    Polygon() = default;

    /// Constructs a polygon from an array of points.
    explicit Polygon(std::vector<Point> points);

    /// Returns the points that define this polygon.
    const std::vector<Point>& points() const;

    /// Adds a point to the polygon.
    void add_point(const Point& point);

    /// Clears all points from the polygon.
    void clear();

    /// Returns the number of points in the polygon.
    size_t point_count() const;

    /// Serializes this polygon to JSON format: { "points": [{...}, {...}, ...] }
    std::string to_json() const;

private:
    std::vector<Point> points_;
};

/// A circle defined by center point and radius.
class Circle {
public:
    /// Constructs a circle with the supplied center and radius.
    explicit Circle(const Point& center, double radius);

    /// Returns the center point of the circle.
    const Point& center() const;

    /// Returns the radius of the circle.
    double radius() const;

    /// Sets the center point.
    void set_center(const Point& center);

    /// Sets the radius.
    void set_radius(double radius);

    /// Serializes this circle to JSON format: { "center": {...}, "radius": <r> }
    std::string to_json() const;

private:
    Point center_;
    double radius_ = 0.0;
};

/// Text annotation positioned in space.
class Text {
public:
    /// Constructs text at the supplied position.
    explicit Text(const Point& position, const std::string& content);

    /// Returns the position (insertion point) of the text.
    const Point& position() const;

    /// Returns the text content/string.
    const std::string& content() const;

    /// Returns the rotation angle in degrees (0-360), or std::nullopt if not set.
    std::optional<double> rotation() const;

    /// Returns the text height in drawing units, or std::nullopt if not set.
    std::optional<double> height() const;

    /// Returns the font name, or std::nullopt if not set.
    std::optional<std::string> font() const;

    /// Sets the position.
    void set_position(const Point& position);

    /// Sets the text content.
    void set_content(const std::string& content);

    /// Sets the rotation angle in degrees.
    void set_rotation(double angle);

    /// Sets the text height in drawing units.
    void set_height(double height);

    /// Sets the font name.
    void set_font(const std::string& font);

    /// Serializes this text to JSON format with position, content, and optional properties.
    std::string to_json() const;

private:
    Point position_;
    std::string content_;
    std::optional<double> rotation_;
    std::optional<double> height_;
    std::optional<std::string> font_;
};

/// A layer - a logical grouping for drawing objects.
class Layer {
public:
    /// Constructs a layer with the supplied name.
    explicit Layer(const std::string& name);

    /// Returns the name of this layer.
    const std::string& name() const;

    /// Returns the color associated with this layer, or std::nullopt if not set.
    std::optional<std::uint32_t> color() const;

    /// Returns whether this layer is visible, or std::nullopt if not set.
    std::optional<bool> visible() const;

    /// Sets the color (typically as RGB or ARGB value).
    void set_color(std::uint32_t color);

    /// Sets the visibility of this layer.
    void set_visible(bool visible);

    /// Serializes this layer to JSON format: { "name": "...", "color": <c>, "visible": <v> }
    std::string to_json() const;

private:
    std::string name_;
    std::optional<std::uint32_t> color_;
    std::optional<bool> visible_;
};

/// A dimension annotation (linear, angular, etc.).
class Dimension {
public:
    /// Constructs a dimension from start point to end point.
    explicit Dimension(const Point& start, const Point& end);

    /// Returns the start point of the dimension.
    const Point& start() const;

    /// Returns the end point of the dimension.
    const Point& end() const;

    /// Returns the dimension value/measurement, or std::nullopt if not set.
    std::optional<double> value() const;

    /// Returns the dimension text/label, or std::nullopt if not set.
    std::optional<std::string> text() const;

    /// Sets the start point.
    void set_start(const Point& start);

    /// Sets the end point.
    void set_end(const Point& end);

    /// Sets the measured value.
    void set_value(double value);

    /// Sets the dimension text label.
    void set_text(const std::string& text);

    /// Serializes this dimension to JSON format with start, end, value, and optional text.
    std::string to_json() const;

private:
    Point start_;
    Point end_;
    std::optional<double> value_;
    std::optional<std::string> text_;
};

}  // namespace dwf_extractor
