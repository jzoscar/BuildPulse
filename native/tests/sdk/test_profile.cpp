#include <gtest/gtest.h>

#include "pulse/sdk/profile.hpp"

using namespace pulse::sdk;

TEST(Profile, SerializeRoundTrip) {
    const auto p = make_test_profile(42, 16, 2);
    auto parsed = parse_profile(serialize(p));
    ASSERT_TRUE(parsed.ok()) << parsed.status().to_string();
    EXPECT_EQ(parsed.value().frame, 42U);
    EXPECT_EQ(parsed.value().x, p.x);
    EXPECT_EQ(parsed.value().z, p.z);
    EXPECT_DOUBLE_EQ(parsed.value().z_offset_mm, 50.0);
}

TEST(Profile, TruncatedPayloadIsRejected) {
    auto bytes = serialize(make_test_profile(1, 8, 0));
    bytes.pop_back();
    EXPECT_FALSE(parse_profile(bytes).ok());
}

TEST(Profile, InvalidPointsAreSkipped) {
    const auto p = make_test_profile(1, 10, 3);
    EXPECT_EQ(to_millimetres(p).size(), 7U);
}

TEST(Profile, StatsInMillimetres) {
    const auto stats = compute_stats(make_test_profile(1, 10, 0));
    EXPECT_EQ(stats.valid, 10U);
    EXPECT_EQ(stats.invalid, 0U);
    EXPECT_NEAR(stats.min_z_mm, 51.0, 1e-9);
    EXPECT_NEAR(stats.max_z_mm, 53.5, 1e-9);
    EXPECT_NEAR(stats.mean_z_mm, 52.25, 1e-9);
}

TEST(Profile, NegativeCountsScaleCorrectly) {
    Profile p;
    p.x = {-10, 10};
    p.z = {-100, 100};
    const auto pts = to_millimetres(p);
    ASSERT_EQ(pts.size(), 2U);
    EXPECT_NEAR(pts[0].x, -1.0, 1e-9);
    EXPECT_NEAR(pts[0].z, -1.0, 1e-9);
}

TEST(Profile, AllInvalidHasEmptyStats) {
    Profile p;
    p.x = {0, 1};
    p.z = {kInvalidRange, kInvalidRange};
    const auto stats = compute_stats(p);
    EXPECT_EQ(stats.valid, 0U);
    EXPECT_EQ(stats.invalid, 2U);
}
