#include "catch2.hpp"

#include "binary_reader.h"

#include <cstring>
#include <filesystem>
#include <fstream>
#include <sstream>

using namespace dwf_extractor;

// Helper function to create a temporary test file with binary data
std::filesystem::path create_test_file(const std::vector<std::uint8_t>& data) {
    static int file_counter = 0;
    std::string filename = "test_binary_" + std::to_string(file_counter++) + ".bin";
    std::filesystem::path temp_file = std::filesystem::temp_directory_path() / filename;
    
    std::ofstream file(temp_file, std::ios::binary);
    file.write(reinterpret_cast<const char*>(data.data()), data.size());
    file.close();
    
    return temp_file;
}

TEST_CASE("BinaryReader: File Operations", "[binary_reader]") {
    // Create test file with simple data
    std::vector<std::uint8_t> test_data = {0x01, 0x02, 0x03, 0x04, 0x05};
    auto temp_file = create_test_file(test_data);
    
    SECTION("Open and validate file") {
        BinaryReader reader;
        REQUIRE(reader.open(temp_file));
        REQUIRE(reader.is_open());
        REQUIRE(reader.size_bytes() == 5);
        REQUIRE(reader.path() == temp_file);
        reader.close();
    }
    
    SECTION("Open non-existent file") {
        BinaryReader reader;
        REQUIRE_FALSE(reader.open("nonexistent_file_xyz.bin"));
        REQUIRE_FALSE(reader.is_open());
        REQUIRE(!reader.error_message().empty());
    }
    
    SECTION("Read full file content") {
        BinaryReader reader;
        reader.open(temp_file);
        auto bytes = reader.bytes();
        REQUIRE(bytes.size() == 5);
        REQUIRE(bytes[0] == 0x01);
        REQUIRE(bytes[4] == 0x05);
        reader.close();
    }
    
    std::filesystem::remove(temp_file);
}

TEST_CASE("BinaryReader: Basic Primitives", "[binary_reader]") {
    // Create file with test data
    std::vector<std::uint8_t> test_data = {
        0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF, 0x00, 0x11
    };
    auto temp_file = create_test_file(test_data);
    
    BinaryReader reader;
    reader.open(temp_file);
    
    SECTION("Read single byte") {
        auto byte = reader.read_byte();
        REQUIRE(byte == 0xAA);
        REQUIRE(reader.tell() == 1);
    }
    
    SECTION("Read multiple bytes") {
        std::vector<std::uint8_t> buffer(3);
        REQUIRE(reader.read_bytes(3, buffer));
        REQUIRE(buffer[0] == 0xAA);
        REQUIRE(buffer[1] == 0xBB);
        REQUIRE(buffer[2] == 0xCC);
        REQUIRE(reader.tell() == 3);
    }
    
    SECTION("Tell and seek") {
        REQUIRE(reader.tell() == 0);
        reader.seek(3);
        REQUIRE(reader.tell() == 3);
        auto byte = reader.read_byte();
        REQUIRE(byte == 0xDD);
    }
    
    SECTION("Skip bytes") {
        reader.skip(2);
        REQUIRE(reader.tell() == 2);
        auto byte = reader.read_byte();
        REQUIRE(byte == 0xCC);
    }
    
    reader.close();
    std::filesystem::remove(temp_file);
}

TEST_CASE("BinaryReader: Little-Endian Integers", "[binary_reader]") {
    // Little-endian: LSB first
    // 0x78 0x56 0x34 0x12 = 0x12345678 (little-endian)
    std::vector<std::uint8_t> test_data = {
        0x78, 0x56, 0x34, 0x12,  // 0x12345678 in little-endian
        0x34, 0x12,              // 0x1234 in little-endian
        0x12                      // single byte
    };
    auto temp_file = create_test_file(test_data);
    
    BinaryReader reader;
    reader.open(temp_file);
    
    SECTION("Read u32 little-endian") {
        auto value = reader.read_u32_le();
        REQUIRE(value == 0x12345678);
    }
    
    SECTION("Read u16 little-endian") {
        auto value = reader.read_u16_le();
        REQUIRE(value == 0x5678);
    }
    
    SECTION("Read i32 little-endian signed") {
        std::vector<std::uint8_t> signed_data = {0xFF, 0xFF, 0xFF, 0xFF};  // -1
        auto temp_signed = create_test_file(signed_data);
        BinaryReader signed_reader;
        signed_reader.open(temp_signed);
        auto value = signed_reader.read_i32_le();
        REQUIRE(value == -1);
        signed_reader.close();
        std::filesystem::remove(temp_signed);
    }
    
    reader.close();
    std::filesystem::remove(temp_file);
}

TEST_CASE("BinaryReader: Big-Endian Integers", "[binary_reader]") {
    // Big-endian: MSB first
    // 0x12 0x34 0x56 0x78 = 0x12345678 (big-endian)
    std::vector<std::uint8_t> test_data = {
        0x12, 0x34, 0x56, 0x78,  // 0x12345678 in big-endian
        0x12, 0x34               // 0x1234 in big-endian
    };
    auto temp_file = create_test_file(test_data);
    
    BinaryReader reader;
    reader.open(temp_file);
    
    SECTION("Read u32 big-endian") {
        auto value = reader.read_u32_be();
        REQUIRE(value == 0x12345678);
    }
    
    SECTION("Read u16 big-endian") {
        auto value = reader.read_u16_be();
        REQUIRE(value == 0x1234);
    }
    
    SECTION("Read i32 big-endian signed") {
        std::vector<std::uint8_t> signed_data = {0xFF, 0xFF, 0xFF, 0xFF};  // -1
        auto temp_signed = create_test_file(signed_data);
        BinaryReader signed_reader;
        signed_reader.open(temp_signed);
        auto value = signed_reader.read_i32_be();
        REQUIRE(value == -1);
        signed_reader.close();
        std::filesystem::remove(temp_signed);
    }
    
    reader.close();
    std::filesystem::remove(temp_file);
}

TEST_CASE("BinaryReader: 64-bit Integers", "[binary_reader]") {
    // u64 little-endian: 0x0102030405060708
    std::vector<std::uint8_t> test_data = {
        0x08, 0x07, 0x06, 0x05, 0x04, 0x03, 0x02, 0x01  // LE
    };
    auto temp_file = create_test_file(test_data);
    
    BinaryReader reader;
    reader.open(temp_file);
    
    SECTION("Read u64 little-endian") {
        auto value = reader.read_u64_le();
        REQUIRE(value == 0x0102030405060708ULL);
    }
    
    reader.close();
    std::filesystem::remove(temp_file);
}

TEST_CASE("BinaryReader: String Reading", "[binary_reader]") {
    // Null-terminated string test
    std::string test_string = "Hello";
    std::vector<std::uint8_t> test_data(test_string.begin(), test_string.end());
    test_data.push_back(0x00);  // null terminator
    test_data.push_back(0x57);  // extra data after string
    
    auto temp_file = create_test_file(test_data);
    
    BinaryReader reader;
    reader.open(temp_file);
    
    SECTION("Read null-terminated string") {
        auto result = reader.read_string();
        REQUIRE(result == "Hello");
    }
    
    SECTION("Read fixed-size string") {
        auto temp_file2 = create_test_file(
            std::vector<std::uint8_t>{'H', 'e', 'l', 'l', 'o', ' ', 'W', 'o', 'r', 'l', 'd'}
        );
        BinaryReader reader2;
        reader2.open(temp_file2);
        auto result = reader2.read_string(5);
        REQUIRE(result == "Hello");
        reader2.close();
        std::filesystem::remove(temp_file2);
    }
    
    reader.close();
    std::filesystem::remove(temp_file);
}

TEST_CASE("BinaryReader: Positioning", "[binary_reader]") {
    std::vector<std::uint8_t> test_data(100);
    std::iota(test_data.begin(), test_data.end(), 0);
    
    auto temp_file = create_test_file(test_data);
    
    BinaryReader reader;
    reader.open(temp_file);
    
    SECTION("Absolute seeking") {
        reader.seek(50);
        REQUIRE(reader.tell() == 50);
        auto byte = reader.read_byte();
        REQUIRE(byte == 50);
    }
    
    SECTION("Relative seeking from current") {
        reader.seek(10);
        reader.seek(5, std::ios::cur);  // Move 5 bytes forward from current pos
        REQUIRE(reader.tell() == 15);
    }
    
    SECTION("Seek from end") {
        reader.seek(-1, std::ios::end);  // Last byte
        REQUIRE(reader.tell() == 99);
        auto byte = reader.read_byte();
        REQUIRE(byte == 99);
    }
    
    reader.close();
    std::filesystem::remove(temp_file);
}

TEST_CASE("BinaryReader: Block Reading", "[binary_reader]") {
    std::vector<std::uint8_t> test_data(100);
    std::iota(test_data.begin(), test_data.end(), 0);
    
    auto temp_file = create_test_file(test_data);
    
    BinaryReader reader;
    reader.open(temp_file);
    
    SECTION("Read block as vector") {
        std::vector<std::uint8_t> block = reader.read_block(10);
        REQUIRE(block.size() == 10);
        for (int i = 0; i < 10; ++i) {
            REQUIRE(block[i] == i);
        }
    }
    
    SECTION("Read block beyond file end") {
        auto block = reader.read_block(1000);
        REQUIRE(block.size() == 100);  // Only reads available data
    }
    
    reader.close();
    std::filesystem::remove(temp_file);
}

TEST_CASE("BinaryReader: EOF Handling", "[binary_reader]") {
    std::vector<std::uint8_t> test_data = {0x01, 0x02};
    auto temp_file = create_test_file(test_data);
    
    BinaryReader reader;
    reader.open(temp_file);
    
    SECTION("Read past end of file") {
        reader.read_byte();  // 0x01
        reader.read_byte();  // 0x02
        auto byte = reader.read_byte();  // Past end
        REQUIRE(byte == 0);  // Returns 0 or default value
    }
    
    SECTION("Multiple bytes read past EOF") {
        std::vector<std::uint8_t> buffer(10);
        REQUIRE_FALSE(reader.read_bytes(10, buffer));  // Should fail
    }
    
    reader.close();
    std::filesystem::remove(temp_file);
}
