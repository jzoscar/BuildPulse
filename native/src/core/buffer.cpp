#include "pulse/core/buffer.hpp"

#include <cstring>
#include <string>

namespace pulse::core {

void ByteWriter::put_u8(std::uint8_t value) { bytes_.push_back(value); }

void ByteWriter::put_u16(std::uint16_t value) {
    put_u8(static_cast<std::uint8_t>(value & 0xFFU));
    put_u8(static_cast<std::uint8_t>((value >> 8) & 0xFFU));
}

void ByteWriter::put_u32(std::uint32_t value) {
    for (int shift = 0; shift < 32; shift += 8) {
        put_u8(static_cast<std::uint8_t>((value >> shift) & 0xFFU));
    }
}

void ByteWriter::put_i16(std::int16_t value) { put_u16(static_cast<std::uint16_t>(value)); }

void ByteWriter::put_f64(double value) {
    std::uint64_t bits = 0;
    std::memcpy(&bits, &value, sizeof bits);  // no type punning: well-defined on every target
    for (int shift = 0; shift < 64; shift += 8) {
        put_u8(static_cast<std::uint8_t>((bits >> shift) & 0xFFU));
    }
}

void ByteWriter::put_bytes(const std::uint8_t* data, std::size_t size) {
    bytes_.insert(bytes_.end(), data, data + size);
}

Status ByteWriter::patch_u32(std::size_t offset, std::uint32_t value) {
    if (offset + 4 > bytes_.size()) {
        return {Code::out_of_range, "patch at " + std::to_string(offset) + " past end"};
    }
    for (int i = 0; i < 4; ++i) {
        bytes_[offset + i] = static_cast<std::uint8_t>((value >> (8 * i)) & 0xFFU);
    }
    return Status::Ok();
}

Status ByteReader::need(std::size_t count) const {
    if (count > remaining()) {
        return {Code::out_of_range, "need " + std::to_string(count) + " bytes, " +
                                        std::to_string(remaining()) + " left"};
    }
    return Status::Ok();
}

Result<std::uint8_t> ByteReader::get_u8() {
    if (auto s = need(1); !s.ok()) {
        return s;
    }
    return data_[pos_++];
}

Result<std::uint16_t> ByteReader::get_u16() {
    if (auto s = need(2); !s.ok()) {
        return s;
    }
    const auto value = static_cast<std::uint16_t>(data_[pos_] | (data_[pos_ + 1] << 8));
    pos_ += 2;
    return value;
}

Result<std::uint32_t> ByteReader::get_u32() {
    if (auto s = need(4); !s.ok()) {
        return s;
    }
    std::uint32_t value = 0;
    for (int i = 0; i < 4; ++i) {
        value |= static_cast<std::uint32_t>(data_[pos_ + i]) << (8 * i);
    }
    pos_ += 4;
    return value;
}

Result<std::int16_t> ByteReader::get_i16() {
    auto raw = get_u16();
    if (!raw.ok()) {
        return raw.status();
    }
    return static_cast<std::int16_t>(raw.value());
}

Result<double> ByteReader::get_f64() {
    if (auto s = need(8); !s.ok()) {
        return s;
    }
    std::uint64_t bits = 0;
    for (int i = 0; i < 8; ++i) {
        bits |= static_cast<std::uint64_t>(data_[pos_ + i]) << (8 * i);
    }
    pos_ += 8;
    double value = 0.0;
    std::memcpy(&value, &bits, sizeof value);
    return value;
}

Status ByteReader::skip(std::size_t count) {
    if (auto s = need(count); !s.ok()) {
        return s;
    }
    pos_ += count;
    return Status::Ok();
}

std::string_view as_string_view(const std::vector<std::uint8_t>& bytes) {
    return {reinterpret_cast<const char*>(bytes.data()), bytes.size()};
}

}  // namespace pulse::core
