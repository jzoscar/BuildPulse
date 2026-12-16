#include "pulse/core/log.hpp"

#include <cstdio>
#include <mutex>
#include <utility>

namespace pulse::core {
namespace {

std::mutex& log_mutex() {
    static std::mutex m;
    return m;
}

LogSink& sink() {
    static LogSink s = [](LogLevel level, const std::string& message) {
        std::fprintf(stderr, "[%s] %s\n", level_name(level), message.c_str());
    };
    return s;
}

LogLevel& minimum_level() {
    static LogLevel level = LogLevel::warning;
    return level;
}

}  // namespace

void set_log_sink(LogSink s) {
    std::lock_guard<std::mutex> lock(log_mutex());
    sink() = std::move(s);
}

void set_log_level(LogLevel minimum) {
    std::lock_guard<std::mutex> lock(log_mutex());
    minimum_level() = minimum;
}

void log(LogLevel level, const std::string& message) {
    std::lock_guard<std::mutex> lock(log_mutex());
    if (static_cast<int>(level) < static_cast<int>(minimum_level()) || !sink()) {
        return;
    }
    sink()(level, message);
}

const char* level_name(LogLevel level) {
    switch (level) {
        case LogLevel::debug: return "debug";
        case LogLevel::info: return "info";
        case LogLevel::warning: return "warning";
        case LogLevel::error: return "error";
    }
    return "unknown";
}

}  // namespace pulse::core
