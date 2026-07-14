cmake_minimum_required(VERSION 3.20)
project(dwf_extractor LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# Fetch nlohmann/json library (header-only) for JSON serialization
include(FetchContent)
FetchContent_Declare(json
    URL https://github.com/nlohmann/json/releases/download/v3.11.2/include.zip
)

# Fetch zlib for compression/decompression
FetchContent_Declare(zlib
    URL https://github.com/madler/zlib/archive/refs/tags/v1.3.tar.gz
    DOWNLOAD_EXTRACT_TIMESTAMP TRUE
)

FetchContent_MakeAvailable(json zlib)

# Enable testing
enable_testing()

add_executable(dwf_extractor
    src/main.cpp
    src/logger.cpp
    src/binary_reader.cpp
    src/binary_analyzer.cpp
    src/dwf_container.cpp
    src/dwfx_container.cpp
    src/file_classifier.cpp
    src/xml_inventory.cpp
    src/xml_relationship_parser.cpp
    src/namespace_analyzer.cpp
    src/drawing_analyzer.cpp
    src/w2d_parser.cpp
    src/json_writer.cpp
    src/geometry.cpp
)

target_compile_features(dwf_extractor PRIVATE cxx_std_17)
target_include_directories(dwf_extractor PRIVATE src)
target_include_directories(dwf_extractor PRIVATE ${json_SOURCE_DIR}/include)
target_include_directories(dwf_extractor PRIVATE ${zlib_SOURCE_DIR} ${zlib_BINARY_DIR})
target_link_libraries(dwf_extractor PRIVATE zlibstatic)

set_target_properties(dwf_extractor PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin"
)

# Test executable - compile tests with a simple main that runs all test cases
add_executable(dwf_extractor_tests
    tests/test_main.cpp
    tests/test_binary_reader.cpp
    src/logger.cpp
    src/binary_reader.cpp
)

target_compile_features(dwf_extractor_tests PRIVATE cxx_std_17)
target_include_directories(dwf_extractor_tests PRIVATE src)
target_include_directories(dwf_extractor_tests PRIVATE ${json_SOURCE_DIR}/include)
target_include_directories(dwf_extractor_tests PRIVATE tests)

set_target_properties(dwf_extractor_tests PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin"
)

add_test(NAME dwf_extractor_tests COMMAND dwf_extractor_tests)
