#pragma once

#include <filesystem>
#include <memory>
#include <string>

namespace dwf_extractor {

/// Logging level enumeration.
enum class LogLevel {
    Debug = 0,
    Info = 1,
    Warning = 2,
    Error = 3,
};

/// Converts a LogLevel to its string representation.
std::string log_level_to_string(LogLevel level);

/// Converts a string to LogLevel (case-insensitive).
LogLevel string_to_log_level(const std::string& str);

/// Thread-safe logger supporting console and file output.
/// This is a singleton-like class that manages all logging for the application.
class Logger {
public:
    /// Gets the global logger instance.
    static Logger& instance();

    /// Initializes the logger with optional file output.
    /// If log_file is empty, only console output is enabled.
    /// @param log_file Path to the log file (optional)
    /// @param min_level Minimum log level to output
    /// @param console_output Whether to write to console
    void initialize(
        const std::filesystem::path& log_file = {},
        LogLevel min_level = LogLevel::Info,
        bool console_output = true
    );

    /// Logs a message at the specified level.
    void log(LogLevel level, const std::string& message);

    /// Logs an info-level message.
    void info(const std::string& message);

    /// Logs a warning-level message.
    void warning(const std::string& message);

    /// Logs an error-level message.
    void error(const std::string& message);

    /// Logs a debug-level message.
    void debug(const std::string& message);

    /// Sets the minimum log level (messages below this level are ignored).
    void set_min_level(LogLevel level);

    /// Returns the current minimum log level.
    LogLevel min_level() const;

    /// Enables or disables console output.
    void set_console_output(bool enabled);

    /// Enables or disables file output.
    void set_file_output(bool enabled);

    /// Closes the log file (if open).
    void close();

private:
    Logger();
    ~Logger();

    // Deleted copy operations
    Logger(const Logger&) = delete;
    Logger& operator=(const Logger&) = delete;

    /// Writes a formatted log message to all enabled outputs.
    void write_log(LogLevel level, const std::string& message);

    /// Formats a log message with timestamp and level.
    std::string format_message(LogLevel level, const std::string& message) const;

    class LoggerImpl;
    std::unique_ptr<LoggerImpl> pimpl_;
};

/// Convenience macro for logging at different levels (optional usage).
/// Usage: LOG_INFO("Message: " << variable);
/// Note: Requires LogLevel::Info messages to be enabled.
#define LOG_INFO(msg) dwf_extractor::Logger::instance().info(msg)
#define LOG_WARNING(msg) dwf_extractor::Logger::instance().warning(msg)
#define LOG_ERROR(msg) dwf_extractor::Logger::instance().error(msg)
#define LOG_DEBUG(msg) dwf_extractor::Logger::instance().debug(msg)

}  // namespace dwf_extractor
