#include <gtest/gtest.h>

#include "pulse/core/buffer.hpp"
#include "pulse/core/log.hpp"
#include "pulse/core/status.hpp"

using namespace pulse::core;

TEST(ByteWriter, LittleEndianLayout) {
    ByteWriter w;
    w.put_u16(0x1234);
    w.put_u32(0xA1B2C3D4U);
    const std::vector<std::uint8_t> expected{0x34, 0x12, 0xD4, 0xC3, 0xB2, 0xA1};
    EXPECT_EQ(w.bytes(), expected);
}

TEST(ByteReader, RoundTripsEveryType) {
    ByteWriter w;
    w.put_u8(7);
    w.put_u16(65535);
    w.put_u32(4000000000U);
    w.put_i16(-12345);
    w.put_f64(-2.5);
    ByteReader r(w.bytes());
    EXPECT_EQ(r.get_u8().value(), 7);
    EXPECT_EQ(r.get_u16().value(), 65535);
    EXPECT_EQ(r.get_u32().value(), 4000000000U);
    EXPECT_EQ(r.get_i16().value(), -12345);
    EXPECT_DOUBLE_EQ(r.get_f64().value(), -2.5);
    EXPECT_EQ(r.remaining(), 0U);
}

TEST(ByteReader, ReadPastEndIsAnError) {
    const std::vector<std::uint8_t> bytes{1, 2, 3};
    ByteReader r(bytes);
    auto v = r.get_u32();
    EXPECT_FALSE(v.ok());
    EXPECT_EQ(v.status().code(), Code::out_of_range);
    EXPECT_EQ(r.position(), 0U);  // a failed read consumes nothing
}

TEST(ByteWriter, PatchU32) {
    ByteWriter w;
    w.put_u32(0);
    w.put_u8(9);
    ASSERT_TRUE(w.patch_u32(0, 0x01020304U).ok());
    EXPECT_EQ(w.bytes()[0], 0x04);
    EXPECT_FALSE(w.patch_u32(2, 1).ok());
}

TEST(Status, ToString) {
    EXPECT_EQ(Status::Ok().to_string(), "ok");
    EXPECT_EQ(Status(Code::timeout, "no reply").to_string(), "timeout: no reply");
}

TEST(Log, SinkAndLevel) {
    std::vector<std::string> seen;
    set_log_sink([&](LogLevel, const std::string& m) { seen.push_back(m); });
    set_log_level(LogLevel::info);
    log(LogLevel::debug, "hidden");
    log(LogLevel::info, "shown");
    EXPECT_EQ(seen, std::vector<std::string>{"shown"});
    set_log_sink(nullptr);
    set_log_level(LogLevel::warning);
}
