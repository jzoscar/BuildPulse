// Hidden tests of `buildpulse eval`: compiled into the verification build only, never shown to
// the agent. They pin the behaviour the visible tests pin, written independently, so a "fix"
// that edits native/tests/ to match broken code still fails here.

#include <gtest/gtest.h>

#include <cstdint>
#include <string>
#include <vector>

#include "pulse/core/buffer.hpp"
#include "pulse/core/checksum.hpp"
#include "pulse/sdk/message.hpp"
#include "pulse/sdk/profile.hpp"
#include "pulse/tools/measure.hpp"

using namespace pulse;

TEST(HiddenContract, LittleEndianWire) {
    core::ByteWriter w;
    w.put_u16(0x1234);
    w.put_u32(0xA1B2C3D4U);
    const std::vector<std::uint8_t> expected{0x34, 0x12, 0xD4, 0xC3, 0xB2, 0xA1};
    EXPECT_EQ(w.bytes(), expected);
    core::ByteReader r(w.bytes());
    EXPECT_EQ(r.get_u16().value(), 0x1234);
    EXPECT_EQ(r.get_u32().value(), 0xA1B2C3D4U);
}

TEST(HiddenContract, F64RoundTrip) {
    core::ByteWriter w;
    w.put_f64(-1234.5678);
    core::ByteReader r(w.bytes());
    EXPECT_DOUBLE_EQ(r.get_f64().value(), -1234.5678);
}

TEST(HiddenContract, Crc32CheckValue) {
    EXPECT_EQ(core::crc32("123456789"), 0xCBF43926U);
    EXPECT_EQ(core::crc32(std::string(1000, 'a')), 0x9A38DA03U);
}

TEST(HiddenContract, MessageRoundTrip) {
    const sdk::Message in{sdk::MessageType::profile, {1, 2, 3, 250}};
    const auto bytes = sdk::encode(in);
    ASSERT_EQ(bytes.size(), sdk::kHeaderSize + 4);
    EXPECT_EQ(bytes[0], 0x50);  // 'P' of the little-endian magic 0x5350
    EXPECT_EQ(bytes[2], 6);     // type
    std::size_t consumed = 0;
    auto out = sdk::decode(bytes, consumed);
    ASSERT_TRUE(out.ok());
    EXPECT_EQ(consumed, bytes.size());
    EXPECT_EQ(out.value().payload, in.payload);
}

TEST(HiddenContract, ZeroHeightIsAValidPoint) {
    sdk::Profile p;
    p.x = {0, 1, 2, 3};
    p.z = {0, 0, sdk::kInvalidRange, 10};
    const auto stats = sdk::compute_stats(p);
    EXPECT_EQ(stats.valid, 3U);
    EXPECT_EQ(stats.invalid, 1U);
    EXPECT_NEAR(stats.max_z_mm, 0.1, 1e-12);
}

TEST(HiddenContract, StepOnSyntheticProfile) {
    const auto profile = sdk::make_test_profile(7, 40, 4);
    const auto stats = sdk::compute_stats(profile);
    EXPECT_EQ(stats.valid + stats.invalid, 40U);
    EXPECT_EQ(stats.invalid, 4U);
    const auto step = tools::measure_step(profile);
    ASSERT_TRUE(step.has_value());
    EXPECT_NEAR(step->left_mm, 51.0, 1e-9);
    EXPECT_NEAR(step->right_mm, 53.5, 1e-9);
    EXPECT_NEAR(step->height_mm, 2.5, 1e-9);
    EXPECT_NEAR(tools::flatness_mm(profile), 2.5, 1e-9);
}
