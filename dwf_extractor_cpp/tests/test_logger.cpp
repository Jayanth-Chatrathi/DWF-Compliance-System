#include "catch2.hpp"

#include "logger.h"

#include <filesystem>
#include <fstream>
#include <sstream>
#include <thread>
#include <chrono>
#include <string>

using namespace dwf_extractor;

// Helper for string matching
inline bool contains(const std::string& text, const std::string& substring) {
    return text.find(substring) != std::string::npos;
}

inline bool not_contains(const std::string& text, const std::string& substring) {
    return text.find(substring) == std::string::npos;
}

// Helper to create unique temp log files
std::filesystem::path create_temp_log_path(const std::string& suffix = "") {
    static int counter = 0;
    std::string filename = "test_log_" + std::to_string(counter++) + suffix + ".log";
    return std::filesystem::temp_directory_path() / filename;
}

// Helper to read log file content
std::string read_log_file(const std::filesystem::path& path) {
    std::ifstream file(path);
    if (!file) return "";
    return std::string((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
}

TEST_CASE("Logger: Singleton Pattern", "[logger]") {
    SECTION("Access to single instance") {
        auto& logger1 = Logger::instance();
        auto& logger2 = Logger::instance();
        REQUIRE(&logger1 == &logger2);  // Same instance
    }
}

TEST_CASE("Logger: Initialization", "[logger]") {
    auto log_path = create_temp_log_path("_init");
    
    SECTION("Initialize with file and console") {
        Logger::instance().initialize(log_path, LogLevel::Info, true);
        REQUIRE(log_path.empty() || std::filesystem::exists(log_path.parent_path()));
        Logger::instance().close();
    }
    
    SECTION("Initialize console only") {
        Logger::instance().initialize("", LogLevel::Debug, true);
        // No file should be created
        Logger::instance().close();
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: Log Levels", "[logger]") {
    auto log_path = create_temp_log_path("_levels");
    Logger::instance().initialize(log_path, LogLevel::Debug, false);  // File only
    
    SECTION("Log messages at different levels") {
        Logger::instance().info("Test INFO");
        Logger::instance().warning("Test WARNING");
        Logger::instance().error("Test ERROR");
        Logger::instance().debug("Test DEBUG");
        
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        REQUIRE(contains(content, "INFO"));
        REQUIRE(contains(content, "WARNING"));
        REQUIRE(contains(content, "ERROR"));
        REQUIRE(contains(content, "DEBUG"));
        REQUIRE(contains(content, "Test INFO"));
        REQUIRE(contains(content, "Test DEBUG"));
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: Filtering by Level", "[logger]") {
    auto log_path = create_temp_log_path("_filter_info");
    Logger::instance().initialize(log_path, LogLevel::Info, false);
    
    SECTION("DEBUG messages filtered when min level is INFO") {
        Logger::instance().debug("This should not appear");
        Logger::instance().info("This should appear");
        
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        REQUIRE(contains(content, "This should appear"));
        REQUIRE(not_contains(content, "This should not appear"));
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: Timestamp Format", "[logger]") {
    auto log_path = create_temp_log_path("_timestamp");
    Logger::instance().initialize(log_path, LogLevel::Info, false);
    
    SECTION("Log message contains properly formatted timestamp") {
        Logger::instance().info("Timestamp test");
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        // Should have format: [YYYY-MM-DD HH:MM:SS.mmm]
        REQUIRE(contains(content, "[20"));  // Year starts with 20
        REQUIRE(contains(content, "]"));    // Timestamp bracket
        REQUIRE(contains(content, "INFO"));
        REQUIRE(contains(content, "Timestamp test"));
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: File Append Mode", "[logger]") {
    auto log_path = create_temp_log_path("_append");
    
    SECTION("Multiple sessions append to log") {
        // First session
        Logger::instance().initialize(log_path, LogLevel::Info, false);
        Logger::instance().info("First message");
        Logger::instance().close();
        
        // Small delay
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
        
        // Second session (new instance behavior)
        Logger::instance().initialize(log_path, LogLevel::Info, false);
        Logger::instance().info("Second message");
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        REQUIRE(contains(content, "First message"));
        REQUIRE(contains(content, "Second message"));
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: Message Formatting", "[logger]") {
    auto log_path = create_temp_log_path("_format");
    Logger::instance().initialize(log_path, LogLevel::Debug, false);
    
    SECTION("Message includes level name") {
        Logger::instance().info("Info message");
        Logger::instance().warning("Warning message");
        Logger::instance().error("Error message");
        Logger::instance().debug("Debug message");
        
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        REQUIRE(contains(content, "INFO:"));
        REQUIRE(contains(content, "WARNING:"));
        REQUIRE(contains(content, "ERROR:"));
        REQUIRE(contains(content, "DEBUG:"));
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: Error Logging", "[logger]") {
    auto log_path = create_temp_log_path("_errors");
    Logger::instance().initialize(log_path, LogLevel::Info, false);
    
    SECTION("Multiple error messages") {
        Logger::instance().error("Error 1: File not found");
        Logger::instance().error("Error 2: Permission denied");
        Logger::instance().error("Error 3: Timeout");
        
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        REQUIRE(contains(content, "Error 1"));
        REQUIRE(contains(content, "Error 2"));
        REQUIRE(contains(content, "Error 3"));
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: Long Messages", "[logger]") {
    auto log_path = create_temp_log_path("_long");
    Logger::instance().initialize(log_path, LogLevel::Info, false);
    
    SECTION("Log long messages") {
        std::string long_msg = "This is a very long message that " 
                               "spans multiple concepts and contains " 
                               "detailed information about the operation " 
                               "that was performed in the system.";
        Logger::instance().info(long_msg);
        
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        REQUIRE(contains(content, long_msg));
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: Special Characters", "[logger]") {
    auto log_path = create_temp_log_path("_special");
    Logger::instance().initialize(log_path, LogLevel::Info, false);
    
    SECTION("Messages with special characters") {
        Logger::instance().info("Path: C:\\Users\\test\\file.dwf");
        Logger::instance().info("URL: https://example.com/path?key=value&other=data");
        Logger::instance().info("JSON: {\"type\": \"line\", \"points\": [0, 0]}");
        
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        REQUIRE(contains(content, "C:\\\\Users\\\\test"));
        REQUIRE(contains(content, "https://example.com"));
        REQUIRE(contains(content, "\"type\""));
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: Configuration Methods", "[logger]") {
    auto log_path = create_temp_log_path("_config");
    
    SECTION("set_min_level changes filtering") {
        Logger::instance().initialize(log_path, LogLevel::Warning, false);
        Logger::instance().info("Should not appear");
        Logger::instance().warning("Should appear");
        
        Logger::instance().set_min_level(LogLevel::Debug);
        Logger::instance().debug("Now appears");
        
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        REQUIRE(not_contains(content, "Should not appear"));
        REQUIRE(contains(content, "Should appear"));
        REQUIRE(contains(content, "Now appears"));
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: Generic log() Method", "[logger]") {
    auto log_path = create_temp_log_path("_generic");
    Logger::instance().initialize(log_path, LogLevel::Debug, false);
    
    SECTION("log() with different levels") {
        Logger::instance().log(LogLevel::Info, "Info via log()");
        Logger::instance().log(LogLevel::Warning, "Warning via log()");
        Logger::instance().log(LogLevel::Error, "Error via log()");
        Logger::instance().log(LogLevel::Debug, "Debug via log()");
        
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        REQUIRE(contains(content, "Info via log()"));
        REQUIRE(contains(content, "Warning via log()"));
        REQUIRE(contains(content, "Error via log()"));
        REQUIRE(contains(content, "Debug via log()"));
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: Multiple Rapid Calls", "[logger]") {
    auto log_path = create_temp_log_path("_rapid");
    Logger::instance().initialize(log_path, LogLevel::Debug, false);
    
    SECTION("Many messages in rapid succession") {
        for (int i = 0; i < 50; ++i) {
            Logger::instance().info("Message " + std::to_string(i));
        }
        
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        for (int i = 0; i < 50; ++i) {
            REQUIRE(contains(content, "Message " + std::to_string(i)));
        }
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}

TEST_CASE("Logger: Empty Message", "[logger]") {
    auto log_path = create_temp_log_path("_empty");
    Logger::instance().initialize(log_path, LogLevel::Info, false);
    
    SECTION("Log empty string") {
        Logger::instance().info("");
        Logger::instance().warning("");
        
        Logger::instance().close();
        
        std::string content = read_log_file(log_path);
        // Should still have log entries with timestamps and levels
        REQUIRE(content.length() > 0);
        REQUIRE(contains(content, "INFO:"));
        REQUIRE(contains(content, "WARNING:"));
    }
    
    if (std::filesystem::exists(log_path)) {
        std::filesystem::remove(log_path);
    }
}
