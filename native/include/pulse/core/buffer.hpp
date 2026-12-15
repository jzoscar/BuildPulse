#pragma once

#include <cstddef>
#include <cstdint>
#include <string_view>
#include <vector>

#include "pulse/core/status.hpp"

namespace pulse::core {

// Little-endian binary writer, independent of the host byte order.
class ByteWriter {
public:
    void put_u8(std::uint8_t value);
    void put_u16(std::uint16_t value);
    void put_u32(std::uint32_t value);
    void put_i16(std::int16_t value);
    void put_f64(double value);
    void put_bytes(const std::uint8_t* data, std::size_t size);

    // Overwrites 4 bytes at offset (used to patch a length or checksum after the fact).
    Status patch_u32(std::size_t offset, std::uint32_t value);

    const std::vector<std::uint8_t>& bytes() const { return bytes_; }
    std::size_t size() const { return bytes_.size(); }

private:
    std::vector<std::uint8_t> bytes_;
};

// Little-endian binary reader over a byte span. Every read is bounds-checked.
class ByteReader {
public:
    ByteReader(const std::uint8_t* data, std::size_t size) : data_(data), size_(size) {}
    explicit ByteReader(const std::vector<std::uint8_t>& bytes)
        : ByteReader(bytes.data(), bytes.size()) {}

    Result<std::uint8_t> get_u8();
    Result<std::uint16_t> get_u16();
    Result<std::uint32_t> get_u32();
    Result<std::int16_t> get_i16();
    Result<double> get_f64();
    Status skip(std::size_t count);

    std::size_t position() const { return pos_; }
    std::size_t remaining() const { return size_ - pos_; }
    const std::uint8_t* current() const { return data_ + pos_; }

private:
    Status need(std::size_t count) const;

    const std::uint8_t* data_;
    std::size_t size_;
    std::size_t pos_ = 0;
};

std::string_view as_string_view(const std::vector<std::uint8_t>& bytes);

}  // namespace pulse::core
