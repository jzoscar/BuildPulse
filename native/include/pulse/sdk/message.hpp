#pragma once

#include <cstdint>
#include <vector>

#include "pulse/core/status.hpp"

namespace pulse::sdk {

// Wire format of one control/data message (little-endian):
//   u16 magic 'PS' | u16 type | u32 payload length | u32 CRC-32 of payload | payload
constexpr std::uint16_t kMagic = 0x5350;
constexpr std::size_t kHeaderSize = 12;
constexpr std::uint32_t kMaxPayload = 1U << 20;

enum class MessageType : std::uint16_t {
    hello = 1,
    get_info = 2,
    info = 3,
    start = 4,
    stop = 5,
    profile = 6,
    error = 7,
};

struct Message {
    MessageType type = MessageType::hello;
    std::vector<std::uint8_t> payload;
};

std::vector<std::uint8_t> encode(const Message& message);

// Decodes one message from the front of `bytes`. On success, `consumed` is set to the number of
// bytes used. A buffer that holds only part of a message returns Code::out_of_range.
core::Result<Message> decode(const std::vector<std::uint8_t>& bytes, std::size_t& consumed);

}  // namespace pulse::sdk
