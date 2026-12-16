#pragma once

#include <string>
#include <utility>

namespace pulse::core {

// Error codes shared by every layer (the platform layer's equivalent of kStatus).
enum class Code {
    ok = 0,
    invalid_argument,
    out_of_range,
    bad_format,
    checksum_mismatch,
    timeout,
    disconnected,
};

const char* code_name(Code code);

// Result of an operation: a code plus a human-readable message.
class Status {
public:
    Status() = default;
    Status(Code code, std::string message) : code_(code), message_(std::move(message)) {}

    static Status Ok() { return {}; }

    bool ok() const { return code_ == Code::ok; }
    Code code() const { return code_; }
    const std::string& message() const { return message_; }
    std::string to_string() const;

private:
    Code code_ = Code::ok;
    std::string message_;
};

// A value or an error.
template <typename T>
class Result {
public:
    Result(T value) : value_(std::move(value)) {}  // NOLINT(google-explicit-constructor)
    Result(Status status) : status_(std::move(status)) {}  // NOLINT(google-explicit-constructor)

    bool ok() const { return status_.ok(); }
    const Status& status() const { return status_; }
    const T& value() const { return value_; }
    T& value() { return value_; }

private:
    T value_{};
    Status status_;
};

}  // namespace pulse::core
