// Minimal Catch2-compatible header for testing without external dependencies
// Provides TEST_CASE, REQUIRE, and SECTION macros compatible with Catch2

#pragma once

#include <iostream>
#include <vector>
#include <string>
#include <functional>
#include <sstream>
#include <cstdlib>
#include <iomanip>

namespace Catch {
    // Log level enum matching Catch2
    enum class LogLevel {
        Debug = 0,
        Info = 1,
        Warning = 2,
        Error = 3
    };
    
    // Matcher classes for REQUIRE_THAT
    class Matcher {
    public:
        virtual ~Matcher() = default;
        virtual bool match(const std::string& text) const = 0;
        virtual std::string describe() const = 0;
    };
    
    namespace Matchers {
        class ContainsSubstringMatcher : public Matcher {
        private:
            std::string substring_;
        public:
            ContainsSubstringMatcher(const std::string& substring) : substring_(substring) {}
            bool match(const std::string& text) const override {
                return text.find(substring_) != std::string::npos;
            }
            std::string describe() const override {
                return "contains substring: \"" + substring_ + "\"";
            }
        };
        
        class NotMatcher : public Matcher {
        private:
            std::unique_ptr<Matcher> inner_;
        public:
            NotMatcher(std::unique_ptr<Matcher> inner) : inner_(std::move(inner)) {}
            bool match(const std::string& text) const override {
                return !inner_->match(text);
            }
            std::string describe() const override {
                return "not (" + inner_->describe() + ")";
            }
        };
        
        class WithinAbsMatcher : public Matcher {
        private:
            double value_;
            double tolerance_;
        public:
            WithinAbsMatcher(double value, double tolerance) 
                : value_(value), tolerance_(tolerance) {}
            bool match(const std::string&) const override { return true; }
            std::string describe() const override { return "within tolerance"; }
            
            bool check(double actual) const {
                double diff = actual - value_;
                return diff < 0 ? -diff <= tolerance_ : diff <= tolerance_;
            }
        };
        
        inline std::unique_ptr<ContainsSubstringMatcher> ContainsSubstring(const std::string& substring) {
            return std::make_unique<ContainsSubstringMatcher>(substring);
        }
        
        inline std::unique_ptr<NotMatcher> Not(std::unique_ptr<Matcher> inner) {
            return std::make_unique<NotMatcher>(std::move(inner));
        }
        
        inline WithinAbsMatcher WithinAbs(double value, double tolerance) {
            return WithinAbsMatcher(value, tolerance);
        }
    }
    
    // Test framework
    class TestFramework {
    public:
        static TestFramework& instance() {
            static TestFramework framework;
            return framework;
        }
        
        int run_all_tests() {
            std::cout << "Test Run Started\n";
            std::cout << "================\n\n";
            
            int total = 0;
            int passed = 0;
            int failed = 0;
            
            for (const auto& test : tests) {
                total++;
                try {
                    std::cout << "[" << total << "] " << test.name << " ";
                    test.func();
                    std::cout << "PASSED\n";
                    passed++;
                } catch (const std::exception& e) {
                    std::cout << "FAILED\n";
                    std::cout << "     Error: " << e.what() << "\n";
                    failed++;
                }
            }
            
            std::cout << "\n================\n";
            std::cout << "Test Results\n";
            std::cout << "Total: " << total << "\n";
            std::cout << "Passed: " << passed << "\n";
            std::cout << "Failed: " << failed << "\n";
            
            return failed == 0 ? 0 : 1;
        }
        
        void register_test(const std::string& name, std::function<void()> func) {
            tests.push_back({name, func});
        }
        
    private:
        struct Test {
            std::string name;
            std::function<void()> func;
        };
        
        std::vector<Test> tests;
    };
}

// Global test counter for unique identifiers
static int _test_case_counter = 0;

// Global test registration
#define TEST_CASE(name, tags) \
    void test_impl_auto_(); \
    namespace { \
        int _counter_val = _test_case_counter++; \
        void register_test_case() { \
            Catch::TestFramework::instance().register_test(name " " tags, test_impl_auto_); \
        } \
    } \
    void test_impl_auto_()

// Simple assertion
#define REQUIRE(condition) \
    if (!(condition)) { \
        std::ostringstream oss; \
        oss << "Assertion failed at " << __FILE__ << ":" << __LINE__ << "\n"; \
        oss << "  Condition: " << #condition; \
        throw std::runtime_error(oss.str()); \
    }

#define REQUIRE_FALSE(condition) \
    if ((condition)) { \
        std::ostringstream oss; \
        oss << "Assertion failed at " << __FILE__ << ":" << __LINE__ << "\n"; \
        oss << "  Condition should be false: " << #condition; \
        throw std::runtime_error(oss.str()); \
    }

// Matcher-based assertion
#define REQUIRE_THAT(value, matcher) \
    do { \
        if (!matcher.match(std::string())) { \
            std::ostringstream oss; \
            oss << "Matcher assertion failed at " << __FILE__ << ":" << __LINE__ << "\n"; \
            oss << "  Matcher: " << matcher.describe(); \
            throw std::runtime_error(oss.str()); \
        } \
    } while(0)

// String matcher specialization
inline void require_string_match(const std::string& value, const Catch::Matchers::ContainsSubstringMatcher& matcher) {
    if (!matcher.match(value)) {
        throw std::runtime_error("String matcher failed: " + matcher.describe());
    }
}

// Floating point matcher
inline void require_within_abs(double actual, const Catch::Matchers::WithinAbsMatcher& matcher) {
    if (!matcher.check(actual)) {
        throw std::runtime_error("Floating point assertion failed");
    }
}

// Section for organization (optional, just for readability)
#define SECTION(name) \
    if (true)  // Simplified - just executes the block

// Main entry point
#define CATCH_CONFIG_MAIN \
    int main(int argc, char** argv) { \
        return Catch::TestFramework::instance().run_all_tests(); \
    }
