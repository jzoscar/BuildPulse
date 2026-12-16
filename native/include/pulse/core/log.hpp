#pragma once

#include <functional>
#include <string>

namespace pulse::core {

enum class LogLevel { debug, info, warning, error };

// Process-wide log sink. Defaults to stderr for warning and above.
using LogSink = std::function<void(LogLevel, const std::string&)>;

void set_log_sink(LogSink sink);
void set_log_level(LogLevel minimum);
void log(LogLevel level, const std::string& message);

const char* level_name(LogLevel level);

}  // namespace pulse::core
