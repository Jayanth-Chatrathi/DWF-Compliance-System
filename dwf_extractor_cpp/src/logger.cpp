#include "logger.h"

#include <chrono>
#include <fstream>
#include <iostream>
#include <iomanip>
#include <mutex>
#include <sstream>

namespace dwf_extractor {

std::string log_level_to_string(LogLevel level)
{
    switch (level) {
        case LogLevel::Debug:
            return "DEBUG";
        case LogLevel::Info:
            return "INFO";
        case LogLevel::Warning:
            return "WARNING";
        case LogLevel::Error:
            return "ERROR";
        default:
            return "UNKNOWN";
    }
}

LogLevel string_to_log_level(const std::string& str)
{
    std::string upper_str = str;
    std::transform(upper_str.begin(), upper_str.end(), upper_str.begin(), ::toupper);

    if (upper_str == "DEBUG") {
        return LogLevel::Debug;
    } else if (upper_str == "INFO") {
        return LogLevel::Info;
    } else if (upper_str == "WARNING") {
        return LogLevel::Warning;
    } else if (upper_str == "ERROR") {
        return LogLevel::Error;
    }
    return LogLevel::Info;  // Default
}

/// Implementation details for the Logger class.
class Logger::LoggerImpl {
public:
    LoggerImpl()
        : min_level_(LogLevel::Info),
          console_output_(true),
          file_output_(false)
    {
    }

    ~LoggerImpl()
    {
        close_file();
    }

    void initialize(
        const std::filesystem::path& log_file,
        LogLevel min_level,
        bool console_output)
    {
        std::lock_guard<std::mutex> lock(mutex_);

        min_level_ = min_level;
        console_output_ = console_output;

        if (!log_file.empty()) {
            log_file_ = log_file;
            open_file();
            file_output_ = true;
        }
    }

    void log(LogLevel level, const std::string& message)
    {
        std::lock_guard<std::mutex> lock(mutex_);

        // Skip if this level is below the minimum
        if (static_cast<int>(level) < static_cast<int>(min_level_)) {
            return;
        }

        std::string formatted = format_message(level, message);

        if (console_output_) {
            if (level == LogLevel::Error || level == LogLevel::Warning) {
                std::cerr << formatted << std::endl;
            } else {
                std::cout << formatted << std::endl;
            }
        }

        if (file_output_ && file_stream_.is_open()) {
            file_stream_ << formatted << std::endl;
            file_stream_.flush();
        }
    }

    void set_min_level(LogLevel level)
    {
        std::lock_guard<std::mutex> lock(mutex_);
        min_level_ = level;
    }

    LogLevel min_level() const
    {
        std::lock_guard<std::mutex> lock(mutex_);
        return min_level_;
    }

    void set_console_output(bool enabled)
    {
        std::lock_guard<std::mutex> lock(mutex_);
        console_output_ = enabled;
    }

    void set_file_output(bool enabled)
    {
        std::lock_guard<std::mutex> lock(mutex_);
        file_output_ = enabled;
    }

    void close()
    {
        std::lock_guard<std::mutex> lock(mutex_);
        close_file();
    }

private:
    void open_file()
    {
        try {
            // Ensure parent directories exist
            if (!log_file_.parent_path().empty()) {
                std::filesystem::create_directories(log_file_.parent_path());
            }

            file_stream_.open(log_file_, std::ios::app);
            if (!file_stream_.is_open()) {
                std::cerr << "Failed to open log file: " << log_file_.string() << std::endl;
                file_output_ = false;
            }
        } catch (const std::exception& e) {
            std::cerr << "Exception opening log file: " << e.what() << std::endl;
            file_output_ = false;
        }
    }

    void close_file()
    {
        if (file_stream_.is_open()) {
            file_stream_.close();
        }
    }

    std::string format_message(LogLevel level, const std::string& message) const
    {
        std::ostringstream oss;

        // Get current time
        auto now = std::chrono::system_clock::now();
        auto time = std::chrono::system_clock::to_time_t(now);
        auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(
            now.time_since_epoch()) % 1000;

        // Format: [YYYY-MM-DD HH:MM:SS.mmm] LEVEL: message
        oss << "["
            << std::put_time(std::localtime(&time), "%Y-%m-%d %H:%M:%S")
            << "." << std::setfill('0') << std::setw(3) << ms.count()
            << "] "
            << std::setfill(' ') << std::setw(7) << log_level_to_string(level)
            << ": " << message;

        return oss.str();
    }

    std::filesystem::path log_file_;
    std::ofstream file_stream_;
    LogLevel min_level_;
    bool console_output_;
    bool file_output_;
    mutable std::mutex mutex_;
};

// Singleton implementation
Logger& Logger::instance()
{
    static Logger instance;
    return instance;
}

Logger::Logger() : pimpl_(std::make_unique<LoggerImpl>()) {}

Logger::~Logger() = default;

void Logger::initialize(
    const std::filesystem::path& log_file,
    LogLevel min_level,
    bool console_output)
{
    pimpl_->initialize(log_file, min_level, console_output);
}

void Logger::log(LogLevel level, const std::string& message)
{
    pimpl_->log(level, message);
}

void Logger::info(const std::string& message)
{
    log(LogLevel::Info, message);
}

void Logger::warning(const std::string& message)
{
    log(LogLevel::Warning, message);
}

void Logger::error(const std::string& message)
{
    log(LogLevel::Error, message);
}

void Logger::debug(const std::string& message)
{
    log(LogLevel::Debug, message);
}

void Logger::set_min_level(LogLevel level)
{
    pimpl_->set_min_level(level);
}

LogLevel Logger::min_level() const
{
    return pimpl_->min_level();
}

void Logger::set_console_output(bool enabled)
{
    pimpl_->set_console_output(enabled);
}

void Logger::set_file_output(bool enabled)
{
    pimpl_->set_file_output(enabled);
}

void Logger::close()
{
    pimpl_->close();
}

}  // namespace dwf_extractor
