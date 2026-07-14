#pragma once

#include <cstdint>
#include <filesystem>
#include <fstream>
#include <ios>
#include <string>
#include <vector>

namespace dwf_extractor {

class BinaryReader {
public:
    /// Constructs a reader for the supplied path. No file I/O happens until open() is called.
    explicit BinaryReader(std::filesystem::path path = {});

    /// Opens the file in binary mode and prepares it for sequential reads.
    bool open();

    /// Returns true when the underlying file stream is open and readable.
    bool is_open() const;

    /// Returns the size of the file in bytes, or 0 when the file cannot be inspected.
    std::size_t size_bytes() const;

    /// Returns the path associated with this reader.
    const std::filesystem::path& path() const;

    /// Returns the full file contents as a byte vector after open() succeeds.
    const std::vector<std::uint8_t>& bytes() const;

    /// Returns the last error message emitted by the reader.
    const std::string& error_message() const;

    /// Returns the current read position from the beginning of the file.
    std::streampos tell() const;

    /// Seeks to the requested position using the provided seek origin.
    bool seek(std::streamoff offset, std::ios::seekdir origin = std::ios::beg);

    /// Moves the current position forward or backward by the supplied number of bytes.
    bool skip(std::streamoff bytes);

    /// Reads a single byte into value.
    bool read_byte(std::uint8_t& value);

    /// Reads a fixed number of bytes into out.
    bool read_bytes(std::size_t count, std::vector<std::uint8_t>& out);

    /// Reads a fixed-size binary block into out.
    bool read_block(std::size_t count, std::vector<std::uint8_t>& out);

    /// Reads a fixed number of bytes and returns them as a std::string.
    bool read_string(std::string& out, std::size_t length);

    /// Reads bytes until a null terminator is encountered or the file ends.
    bool read_string(std::string& out, char terminator = '\0');

    /// Reads a 16-bit integer stored in little-endian byte order.
    bool read_u16_le(std::uint16_t& value);

    /// Reads a 32-bit integer stored in little-endian byte order.
    bool read_u32_le(std::uint32_t& value);

    /// Reads a 64-bit integer stored in little-endian byte order.
    bool read_u64_le(std::uint64_t& value);

    /// Reads a 16-bit integer stored in big-endian byte order.
    bool read_u16_be(std::uint16_t& value);

    /// Reads a 32-bit integer stored in big-endian byte order.
    bool read_u32_be(std::uint32_t& value);

    /// Reads a 64-bit integer stored in big-endian byte order.
    bool read_u64_be(std::uint64_t& value);

    /// Reads a 16-bit signed integer stored in little-endian byte order.
    bool read_i16_le(std::int16_t& value);

    /// Reads a 32-bit signed integer stored in little-endian byte order.
    bool read_i32_le(std::int32_t& value);

    /// Reads a 64-bit signed integer stored in little-endian byte order.
    bool read_i64_le(std::int64_t& value);

    /// Reads a 16-bit signed integer stored in big-endian byte order.
    bool read_i16_be(std::int16_t& value);

    /// Reads a 32-bit signed integer stored in big-endian byte order.
    bool read_i32_be(std::int32_t& value);

    /// Reads a 64-bit signed integer stored in big-endian byte order.
    bool read_i64_be(std::int64_t& value);

private:
    std::filesystem::path path_;
    std::ifstream input_;
    std::vector<std::uint8_t> bytes_;
    std::string error_message_;
};

}  // namespace dwf_extractor
