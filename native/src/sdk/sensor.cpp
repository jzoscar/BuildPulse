#include "pulse/sdk/sensor.hpp"

#include <utility>

#include "pulse/core/buffer.hpp"
#include "pulse/core/log.hpp"

namespace pulse::sdk {

using core::Code;
using core::Status;

namespace {

std::vector<std::uint8_t> string_payload(const std::string& text) {
    return {text.begin(), text.end()};
}

}  // namespace

std::string format_version(std::uint32_t version) {
    return std::to_string((version >> 24) & 0xFFU) + "." + std::to_string((version >> 16) & 0xFFU) +
           "." + std::to_string(version & 0xFFFFU);
}

// ---------------------------------------------------------------------------------------------
// Sensor (client)

Sensor::Sensor(std::unique_ptr<Transport> transport) : transport_(std::move(transport)) {}

core::Result<Message> Sensor::read_message(int timeout_ms) {
    for (int attempt = 0; attempt < 2; ++attempt) {
        std::size_t consumed = 0;
        auto message = decode(rx_, consumed);
        if (message.ok()) {
            rx_.erase(rx_.begin(), rx_.begin() + static_cast<std::ptrdiff_t>(consumed));
            return message;
        }
        if (message.status().code() != Code::out_of_range) {
            rx_.clear();  // corrupt stream: resynchronise on the next message
            return message.status();
        }
        if (auto s = transport_->receive(rx_, timeout_ms); !s.ok()) {
            return s;
        }
    }
    return Status{Code::timeout, "no complete message"};
}

core::Result<Message> Sensor::request(const Message& message, MessageType expected,
                                      int timeout_ms) {
    if (auto s = transport_->send(encode(message)); !s.ok()) {
        connected_ = false;
        return s;
    }
    auto reply = read_message(timeout_ms);
    if (!reply.ok()) {
        return reply.status();
    }
    if (reply.value().type == MessageType::error) {
        return Status{Code::invalid_argument,
                      std::string(core::as_string_view(reply.value().payload))};
    }
    if (reply.value().type != expected) {
        return Status{Code::bad_format, "unexpected reply type"};
    }
    return reply;
}

Status Sensor::connect(int timeout_ms) {
    auto reply = request({MessageType::hello, string_payload("pulse-sdk")}, MessageType::hello,
                         timeout_ms);
    connected_ = reply.ok();
    if (!connected_) {
        core::log(core::LogLevel::warning, "connect failed: " + reply.status().to_string());
    }
    return reply.status();
}

core::Result<SensorInfo> Sensor::info(int timeout_ms) {
    auto reply = request({MessageType::get_info, {}}, MessageType::info, timeout_ms);
    if (!reply.ok()) {
        return reply.status();
    }
    core::ByteReader r(reply.value().payload);
    auto version = r.get_u32();
    auto model_len = r.get_u16();
    if (!model_len.ok() || r.remaining() < model_len.value()) {
        return Status{Code::bad_format, "info payload truncated"};
    }
    SensorInfo info;
    info.firmware_version = version.value();
    info.model.assign(reinterpret_cast<const char*>(r.current()), model_len.value());
    (void)r.skip(model_len.value());
    info.serial.assign(reinterpret_cast<const char*>(r.current()), r.remaining());
    return info;
}

Status Sensor::start() {
    return request({MessageType::start, {}}, MessageType::start, 1000).status();
}

Status Sensor::stop() { return request({MessageType::stop, {}}, MessageType::stop, 1000).status(); }

core::Result<Profile> Sensor::next_profile(int timeout_ms) {
    auto message = read_message(timeout_ms);
    if (!message.ok()) {
        return message.status();
    }
    if (message.value().type != MessageType::profile) {
        return Status{Code::bad_format, "expected a profile message"};
    }
    return parse_profile(message.value().payload);
}

// ---------------------------------------------------------------------------------------------
// Simulated sensor (firmware side)

SimulatedSensorTransport::SimulatedSensorTransport(std::string model, std::string serial,
                                                   std::uint32_t firmware) {
    info_.model = std::move(model);
    info_.serial = std::move(serial);
    info_.firmware_version = firmware;
}

void SimulatedSensorTransport::queue(const Message& message) {
    const auto bytes = encode(message);
    tx_.insert(tx_.end(), bytes.begin(), bytes.end());
}

void SimulatedSensorTransport::respond(const Message& request) {
    switch (request.type) {
        case MessageType::hello:
            queue({MessageType::hello, string_payload(info_.model)});
            break;
        case MessageType::get_info: {
            core::ByteWriter w;
            w.put_u32(info_.firmware_version);
            w.put_u16(static_cast<std::uint16_t>(info_.model.size()));
            w.put_bytes(reinterpret_cast<const std::uint8_t*>(info_.model.data()),
                        info_.model.size());
            w.put_bytes(reinterpret_cast<const std::uint8_t*>(info_.serial.data()),
                        info_.serial.size());
            queue({MessageType::info, w.bytes()});
            break;
        }
        case MessageType::start:
            running_ = true;
            queue({MessageType::start, {}});
            break;
        case MessageType::stop:
            running_ = false;
            queue({MessageType::stop, {}});
            break;
        default:
            queue({MessageType::error, string_payload("unsupported request")});
            break;
    }
}

Status SimulatedSensorTransport::send(const std::vector<std::uint8_t>& bytes) {
    if (disconnected_) {
        return {Code::disconnected, "sensor not reachable"};
    }
    rx_.insert(rx_.end(), bytes.begin(), bytes.end());
    for (;;) {
        std::size_t consumed = 0;
        auto request = decode(rx_, consumed);
        if (!request.ok()) {
            if (request.status().code() != Code::out_of_range) {
                rx_.clear();
                queue({MessageType::error, string_payload(request.status().to_string())});
            }
            break;
        }
        rx_.erase(rx_.begin(), rx_.begin() + static_cast<std::ptrdiff_t>(consumed));
        respond(request.value());
    }
    return Status::Ok();
}

Status SimulatedSensorTransport::receive(std::vector<std::uint8_t>& out, int /*timeout_ms*/) {
    if (disconnected_) {
        return {Code::disconnected, "sensor not reachable"};
    }
    if (tx_.empty() && running_) {
        queue({MessageType::profile, serialize(make_test_profile(frame_++, 64,
                                                                 dropouts_per_profile))});
    }
    if (tx_.empty()) {
        return {Code::timeout, "no data"};
    }
    out.insert(out.end(), tx_.begin(), tx_.end());
    tx_.clear();
    return Status::Ok();
}

}  // namespace pulse::sdk
