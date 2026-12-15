#include "pulse/sdk/message.hpp"

#include <string>

#include "pulse/core/buffer.hpp"
#include "pulse/core/checksum.hpp"

namespace pulse::sdk {

using core::Code;

std::vector<std::uint8_t> encode(const Message& message) {
    core::ByteWriter w;
    w.put_u16(kMagic);
    w.put_u16(static_cast<std::uint16_t>(message.type));
    w.put_u32(static_cast<std::uint32_t>(message.payload.size()));
    w.put_u32(core::crc32(core::as_string_view(message.payload)));
    w.put_bytes(message.payload.data(), message.payload.size());
    return w.bytes();
}

core::Result<Message> decode(const std::vector<std::uint8_t>& bytes, std::size_t& consumed) {
    consumed = 0;
    core::ByteReader r(bytes);
    auto magic = r.get_u16();
    auto type = r.get_u16();
    auto length = r.get_u32();
    auto crc = r.get_u32();
    if (!crc.ok()) {
        return core::Status{Code::out_of_range, "incomplete header"};
    }
    if (magic.value() != kMagic) {
        return core::Status{Code::bad_format, "bad magic"};
    }
    if (length.value() > kMaxPayload) {
        return core::Status{Code::bad_format,
                            "payload of " + std::to_string(length.value()) + " bytes too large"};
    }
    if (r.remaining() < length.value()) {
        return core::Status{Code::out_of_range, "incomplete payload"};
    }
    Message message;
    message.type = static_cast<MessageType>(type.value());
    message.payload.assign(r.current(), r.current() + length.value());
    if (core::crc32(core::as_string_view(message.payload)) != crc.value()) {
        return core::Status{Code::checksum_mismatch, "payload CRC mismatch"};
    }
    consumed = kHeaderSize + length.value();
    return message;
}

}  // namespace pulse::sdk
