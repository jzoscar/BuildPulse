#pragma once

#include <cstdint>
#include <deque>
#include <memory>
#include <string>
#include <vector>

#include "pulse/core/status.hpp"
#include "pulse/sdk/message.hpp"
#include "pulse/sdk/profile.hpp"

namespace pulse::sdk {

// Byte transport to a sensor (TCP socket on a device, in-memory loopback in tests).
class Transport {
public:
    virtual ~Transport() = default;
    virtual core::Status send(const std::vector<std::uint8_t>& bytes) = 0;
    // Appends whatever is available to `out`; Code::timeout if nothing arrives.
    virtual core::Status receive(std::vector<std::uint8_t>& out, int timeout_ms) = 0;
};

struct SensorInfo {
    std::string model;
    std::string serial;
    std::uint32_t firmware_version = 0;
};

// Client side of the sensor protocol: hello, get_info, start/stop, profile stream.
class Sensor {
public:
    explicit Sensor(std::unique_ptr<Transport> transport);

    core::Status connect(int timeout_ms = 1000);
    core::Result<SensorInfo> info(int timeout_ms = 1000);
    core::Status start();
    core::Status stop();
    core::Result<Profile> next_profile(int timeout_ms = 1000);

    bool connected() const { return connected_; }

private:
    core::Result<Message> request(const Message& message, MessageType expected, int timeout_ms);
    core::Result<Message> read_message(int timeout_ms);

    std::unique_ptr<Transport> transport_;
    std::vector<std::uint8_t> rx_;
    bool connected_ = false;
};

// In-memory simulated sensor: answers the protocol like firmware would. Used by unit tests and
// by `pulse demo`; the same protocol is spoken by LabForge's simulated rigs.
class SimulatedSensorTransport : public Transport {
public:
    SimulatedSensorTransport(std::string model, std::string serial, std::uint32_t firmware);

    core::Status send(const std::vector<std::uint8_t>& bytes) override;
    core::Status receive(std::vector<std::uint8_t>& out, int timeout_ms) override;

    void disconnect() { disconnected_ = true; }
    std::size_t dropouts_per_profile = 3;

private:
    void respond(const Message& request);
    void queue(const Message& message);

    SensorInfo info_;
    std::vector<std::uint8_t> rx_;
    std::deque<std::uint8_t> tx_;
    bool running_ = false;
    bool disconnected_ = false;
    std::uint32_t frame_ = 0;
};

std::string format_version(std::uint32_t version);

}  // namespace pulse::sdk
