#include "pulse/core/status.hpp"

namespace pulse::core {

const char* code_name(Code code) {
    switch (code) {
        case Code::ok: return "ok";
        case Code::invalid_argument: return "invalid_argument";
        case Code::out_of_range: return "out_of_range";
        case Code::bad_format: return "bad_format";
        case Code::checksum_mismatch: return "checksum_mismatch";
        case Code::timeout: return "timeout";
        case Code::disconnected: return "disconnected";
    }
    return "unknown";
}

std::string Status::to_string() const {
    if (ok()) {
        return "ok";
    }
    return std::string(code_name(code_)) + ": " + message_;
}

}  // namespace pulse::core
