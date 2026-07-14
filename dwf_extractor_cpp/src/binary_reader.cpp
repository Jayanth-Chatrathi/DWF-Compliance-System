#include "binary_reader.h"

#include <algorithm>
#include <iterator>

namespace dwf_extractor {

BinaryReader::BinaryReader(std::filesystem::path path) : path_(std::move(path)) {}

bool BinaryReader::open()
{
    bytes_.clear();
    error_message_.clear();
    input_.close();

    input_.open(path_, std::ios::binary);
    if (!input_) {
        error_message_ = "Unable to open file.";
        return false;
    }

    input_.seekg(0, std::ios::end);
    const auto end_pos = input_.tellg();
    if (end_pos < 0) {
        error_message_ = "Unable to determine file size.";
        input_.close();
        return false;
    }

    input_.seekg(0, std::ios::beg);
    bytes_.resize(static_cast<std::size_t>(end_pos));
    if (!bytes_.empty()) {
        input_.read(reinterpret_cast<char*>(bytes_.data()), static_cast<std::streamsize>(bytes_.size()));
        if (!input_) {
            error_message_ = "Unable to read file contents.";
            bytes_.clear();
            input_.close();
            return false;
        }
    }

    return true;
}

bool BinaryReader::is_open() const
{
    return input_.is_open();
}

std::size_t BinaryReader::size_bytes() const
{
    return bytes_.size();
}

const std::filesystem::path& BinaryReader::path() const
{
    return path_;
}

const std::vector<std::uint8_t>& BinaryReader::bytes() const
{
    return bytes_;
}

const std::string& BinaryReader::error_message() const
{
    return error_message_;
}

std::streampos BinaryReader::tell() const
{
    return const_cast<BinaryReader*>(this)->input_.tellg();
}

bool BinaryReader::seek(std::streamoff offset, std::ios::seekdir origin)
{
    if (!input_.is_open()) {
        error_message_ = "Reader is not open.";
        return false;
    }

    input_.seekg(offset, origin);
    if (!input_) {
        error_message_ = "Seek operation failed.";
        return false;
    }

    error_message_.clear();
    return true;
}

bool BinaryReader::skip(std::streamoff bytes)
{
    return seek(bytes, std::ios::cur);
}

bool BinaryReader::read_byte(std::uint8_t& value)
{
    char raw = 0;
    input_.get(raw);
    if (!input_) {
        error_message_ = "Failed to read byte.";
        return false;
    }

    value = static_cast<std::uint8_t>(raw);
    error_message_.clear();
    return true;
}

bool BinaryReader::read_bytes(std::size_t count, std::vector<std::uint8_t>& out)
{
    if (!input_.is_open()) {
        error_message_ = "Reader is not open.";
        return false;
    }

    out.resize(count);
    if (count == 0) {
        error_message_.clear();
        return true;
    }

    input_.read(reinterpret_cast<char*>(out.data()), static_cast<std::streamsize>(count));
    if (!input_) {
        error_message_ = "Failed to read the requested number of bytes.";
        out.clear();
        return false;
    }

    error_message_.clear();
    return true;
}

bool BinaryReader::read_block(std::size_t count, std::vector<std::uint8_t>& out)
{
    return read_bytes(count, out);
}

bool BinaryReader::read_string(std::string& out, std::size_t length)
{
    if (!input_.is_open()) {
        error_message_ = "Reader is not open.";
        return false;
    }

    if (length == 0) {
        out.clear();
        error_message_.clear();
        return true;
    }

    std::vector<std::uint8_t> bytes;
    if (!read_bytes(length, bytes)) {
        return false;
    }

    out.assign(reinterpret_cast<const char*>(bytes.data()), bytes.size());
    error_message_.clear();
    return true;
}

bool BinaryReader::read_string(std::string& out, char terminator)
{
    if (!input_.is_open()) {
        error_message_ = "Reader is not open.";
        return false;
    }

    out.clear();
    char byte = 0;
    while (input_.get(byte)) {
        if (byte == terminator) {
            break;
        }
        out.push_back(byte);
    }

    if (!input_.eof() && !input_) {
        error_message_ = "Failed while reading string.";
        return false;
    }

    error_message_.clear();
    return true;
}

bool BinaryReader::read_u16_le(std::uint16_t& value)
{
    std::vector<std::uint8_t> bytes;
    if (!read_bytes(2, bytes)) {
        return false;
    }
    value = static_cast<std::uint16_t>(bytes[0] | (bytes[1] << 8));
    return true;
}

bool BinaryReader::read_u32_le(std::uint32_t& value)
{
    std::vector<std::uint8_t> bytes;
    if (!read_bytes(4, bytes)) {
        return false;
    }
    value = static_cast<std::uint32_t>(bytes[0]) |
            (static_cast<std::uint32_t>(bytes[1]) << 8) |
            (static_cast<std::uint32_t>(bytes[2]) << 16) |
            (static_cast<std::uint32_t>(bytes[3]) << 24);
    return true;
}

bool BinaryReader::read_u64_le(std::uint64_t& value)
{
    std::vector<std::uint8_t> bytes;
    if (!read_bytes(8, bytes)) {
        return false;
    }
    value = static_cast<std::uint64_t>(bytes[0]) |
            (static_cast<std::uint64_t>(bytes[1]) << 8) |
            (static_cast<std::uint64_t>(bytes[2]) << 16) |
            (static_cast<std::uint64_t>(bytes[3]) << 24) |
            (static_cast<std::uint64_t>(bytes[4]) << 32) |
            (static_cast<std::uint64_t>(bytes[5]) << 40) |
            (static_cast<std::uint64_t>(bytes[6]) << 48) |
            (static_cast<std::uint64_t>(bytes[7]) << 56);
    return true;
}

bool BinaryReader::read_u16_be(std::uint16_t& value)
{
    std::vector<std::uint8_t> bytes;
    if (!read_bytes(2, bytes)) {
        return false;
    }
    value = static_cast<std::uint16_t>((bytes[0] << 8) | bytes[1]);
    return true;
}

bool BinaryReader::read_u32_be(std::uint32_t& value)
{
    std::vector<std::uint8_t> bytes;
    if (!read_bytes(4, bytes)) {
        return false;
    }
    value = (static_cast<std::uint32_t>(bytes[0]) << 24) |
            (static_cast<std::uint32_t>(bytes[1]) << 16) |
            (static_cast<std::uint32_t>(bytes[2]) << 8) |
            static_cast<std::uint32_t>(bytes[3]);
    return true;
}

bool BinaryReader::read_u64_be(std::uint64_t& value)
{
    std::vector<std::uint8_t> bytes;
    if (!read_bytes(8, bytes)) {
        return false;
    }
    value = (static_cast<std::uint64_t>(bytes[0]) << 56) |
            (static_cast<std::uint64_t>(bytes[1]) << 48) |
            (static_cast<std::uint64_t>(bytes[2]) << 40) |
            (static_cast<std::uint64_t>(bytes[3]) << 32) |
            (static_cast<std::uint64_t>(bytes[4]) << 24) |
            (static_cast<std::uint64_t>(bytes[5]) << 16) |
            (static_cast<std::uint64_t>(bytes[6]) << 8) |
            static_cast<std::uint64_t>(bytes[7]);
    return true;
}

bool BinaryReader::read_i16_le(std::int16_t& value)
{
    std::uint16_t raw = 0;
    if (!read_u16_le(raw)) {
        return false;
    }
    value = static_cast<std::int16_t>(raw);
    return true;
}

bool BinaryReader::read_i32_le(std::int32_t& value)
{
    std::uint32_t raw = 0;
    if (!read_u32_le(raw)) {
        return false;
    }
    value = static_cast<std::int32_t>(raw);
    return true;
}

bool BinaryReader::read_i64_le(std::int64_t& value)
{
    std::uint64_t raw = 0;
    if (!read_u64_le(raw)) {
        return false;
    }
    value = static_cast<std::int64_t>(raw);
    return true;
}

bool BinaryReader::read_i16_be(std::int16_t& value)
{
    std::uint16_t raw = 0;
    if (!read_u16_be(raw)) {
        return false;
    }
    value = static_cast<std::int16_t>(raw);
    return true;
}

bool BinaryReader::read_i32_be(std::int32_t& value)
{
    std::uint32_t raw = 0;
    if (!read_u32_be(raw)) {
        return false;
    }
    value = static_cast<std::int32_t>(raw);
    return true;
}

bool BinaryReader::read_i64_be(std::int64_t& value)
{
    std::uint64_t raw = 0;
    if (!read_u64_be(raw)) {
        return false;
    }
    value = static_cast<std::int64_t>(raw);
    return true;
}

}  // namespace dwf_extractor
