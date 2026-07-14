#include "geometry.h"

#include <iomanip>
#include <sstream>

namespace dwf_extractor {

// ============================================================================
// Point Implementation
// ============================================================================

Point::Point(double x, double y) : x_(x), y_(y) {}

double Point::x() const
{
    return x_;
}

double Point::y() const
{
    return y_;
}

void Point::set_x(double x)
{
    x_ = x;
}

void Point::set_y(double y)
{
    y_ = y;
}

std::string Point::to_json() const
{
    std::ostringstream out;
    out << std::fixed << std::setprecision(6);
    out << "{ \"x\": " << x_ << ", \"y\": " << y_ << " }";
    return out.str();
}

// ============================================================================
// BoundingBox Implementation
// ============================================================================

BoundingBox::BoundingBox(const Point& min, const Point& max) : min_(min), max_(max) {}

const Point& BoundingBox::min() const
{
    return min_;
}

const Point& BoundingBox::max() const
{
    return max_;
}

void BoundingBox::set_min(const Point& min)
{
    min_ = min;
}

void BoundingBox::set_max(const Point& max)
{
    max_ = max;
}

double BoundingBox::width() const
{
    return max_.x() - min_.x();
}

double BoundingBox::height() const
{
    return max_.y() - min_.y();
}

std::string BoundingBox::to_json() const
{
    std::ostringstream out;
    out << "{ \"min\": " << min_.to_json() << ", \"max\": " << max_.to_json() << " }";
    return out.str();
}

// ============================================================================
// Line Implementation
// ============================================================================

Line::Line(const Point& start, const Point& end) : start_(start), end_(end) {}

const Point& Line::start() const
{
    return start_;
}

const Point& Line::end() const
{
    return end_;
}

void Line::set_start(const Point& start)
{
    start_ = start;
}

void Line::set_end(const Point& end)
{
    end_ = end;
}

std::string Line::to_json() const
{
    std::ostringstream out;
    out << "{ \"start\": " << start_.to_json() << ", \"end\": " << end_.to_json() << " }";
    return out.str();
}

// ============================================================================
// Polyline Implementation
// ============================================================================

Polyline::Polyline(std::vector<Point> points) : points_(std::move(points)) {}

const std::vector<Point>& Polyline::points() const
{
    return points_;
}

void Polyline::add_point(const Point& point)
{
    points_.push_back(point);
}

void Polyline::clear()
{
    points_.clear();
}

size_t Polyline::point_count() const
{
    return points_.size();
}

std::string Polyline::to_json() const
{
    std::ostringstream out;
    out << "{ \"points\": [";
    for (size_t i = 0; i < points_.size(); ++i) {
        out << points_[i].to_json();
        if (i + 1 < points_.size()) {
            out << ", ";
        }
    }
    out << "] }";
    return out.str();
}

// ============================================================================
// Polygon Implementation
// ============================================================================

Polygon::Polygon(std::vector<Point> points) : points_(std::move(points)) {}

const std::vector<Point>& Polygon::points() const
{
    return points_;
}

void Polygon::add_point(const Point& point)
{
    points_.push_back(point);
}

void Polygon::clear()
{
    points_.clear();
}

size_t Polygon::point_count() const
{
    return points_.size();
}

std::string Polygon::to_json() const
{
    std::ostringstream out;
    out << "{ \"points\": [";
    for (size_t i = 0; i < points_.size(); ++i) {
        out << points_[i].to_json();
        if (i + 1 < points_.size()) {
            out << ", ";
        }
    }
    out << "] }";
    return out.str();
}

// ============================================================================
// Circle Implementation
// ============================================================================

Circle::Circle(const Point& center, double radius) : center_(center), radius_(radius) {}

const Point& Circle::center() const
{
    return center_;
}

double Circle::radius() const
{
    return radius_;
}

void Circle::set_center(const Point& center)
{
    center_ = center;
}

void Circle::set_radius(double radius)
{
    radius_ = radius;
}

std::string Circle::to_json() const
{
    std::ostringstream out;
    out << std::fixed << std::setprecision(6);
    out << "{ \"center\": " << center_.to_json() << ", \"radius\": " << radius_ << " }";
    return out.str();
}

// ============================================================================
// Text Implementation
// ============================================================================

Text::Text(const Point& position, const std::string& content)
    : position_(position), content_(content)
{
}

const Point& Text::position() const
{
    return position_;
}

const std::string& Text::content() const
{
    return content_;
}

std::optional<double> Text::rotation() const
{
    return rotation_;
}

std::optional<double> Text::height() const
{
    return height_;
}

std::optional<std::string> Text::font() const
{
    return font_;
}

void Text::set_position(const Point& position)
{
    position_ = position;
}

void Text::set_content(const std::string& content)
{
    content_ = content;
}

void Text::set_rotation(double angle)
{
    rotation_ = angle;
}

void Text::set_height(double height)
{
    height_ = height;
}

void Text::set_font(const std::string& font)
{
    font_ = font;
}

std::string Text::to_json() const
{
    std::ostringstream out;
    out << "{ \"position\": " << position_.to_json()
        << ", \"content\": \"" << content_ << "\"";

    if (rotation_.has_value()) {
        out << std::fixed << std::setprecision(6);
        out << ", \"rotation\": " << rotation_.value();
    }

    if (height_.has_value()) {
        out << std::fixed << std::setprecision(6);
        out << ", \"height\": " << height_.value();
    }

    if (font_.has_value()) {
        out << ", \"font\": \"" << font_.value() << "\"";
    }

    out << " }";
    return out.str();
}

// ============================================================================
// Layer Implementation
// ============================================================================

Layer::Layer(const std::string& name) : name_(name) {}

const std::string& Layer::name() const
{
    return name_;
}

std::optional<std::uint32_t> Layer::color() const
{
    return color_;
}

std::optional<bool> Layer::visible() const
{
    return visible_;
}

void Layer::set_color(std::uint32_t color)
{
    color_ = color;
}

void Layer::set_visible(bool visible)
{
    visible_ = visible;
}

std::string Layer::to_json() const
{
    std::ostringstream out;
    out << "{ \"name\": \"" << name_ << "\"";

    if (color_.has_value()) {
        out << ", \"color\": " << color_.value();
    }

    if (visible_.has_value()) {
        out << ", \"visible\": " << (visible_.value() ? "true" : "false");
    }

    out << " }";
    return out.str();
}

// ============================================================================
// Dimension Implementation
// ============================================================================

Dimension::Dimension(const Point& start, const Point& end) : start_(start), end_(end) {}

const Point& Dimension::start() const
{
    return start_;
}

const Point& Dimension::end() const
{
    return end_;
}

std::optional<double> Dimension::value() const
{
    return value_;
}

std::optional<std::string> Dimension::text() const
{
    return text_;
}

void Dimension::set_start(const Point& start)
{
    start_ = start;
}

void Dimension::set_end(const Point& end)
{
    end_ = end;
}

void Dimension::set_value(double value)
{
    value_ = value;
}

void Dimension::set_text(const std::string& text)
{
    text_ = text;
}

std::string Dimension::to_json() const
{
    std::ostringstream out;
    out << "{ \"start\": " << start_.to_json()
        << ", \"end\": " << end_.to_json();

    if (value_.has_value()) {
        out << std::fixed << std::setprecision(6);
        out << ", \"value\": " << value_.value();
    }

    if (text_.has_value()) {
        out << ", \"text\": \"" << text_.value() << "\"";
    }

    out << " }";
    return out.str();
}

}  // namespace dwf_extractor
