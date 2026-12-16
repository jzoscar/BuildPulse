#include <gtest/gtest.h>

#include "pulse/tools/measure.hpp"

using namespace pulse;

TEST(Measure, StepHeightOfTestProfile) {
    const auto step = tools::measure_step(sdk::make_test_profile(1, 64, 0));
    ASSERT_TRUE(step.has_value());
    EXPECT_NEAR(step->height_mm, 2.5, 1e-9);
    EXPECT_NEAR(step->left_mm, 51.0, 1e-9);
    EXPECT_NEAR(step->edge_x_mm, 3.2, 1e-9);
}

TEST(Measure, StepIgnoresDropouts) {
    const auto step = tools::measure_step(sdk::make_test_profile(1, 64, 5));
    ASSERT_TRUE(step.has_value());
    EXPECT_NEAR(step->height_mm, 2.5, 1e-9);
}

TEST(Measure, TooFewPoints) {
    EXPECT_FALSE(tools::measure_step(sdk::make_test_profile(1, 3, 0)).has_value());
}

TEST(Measure, Flatness) {
    EXPECT_NEAR(tools::flatness_mm(sdk::make_test_profile(1, 20, 0)), 2.5, 1e-9);
}

TEST(Measure, SmoothKeepsLengthAndAveragesEdges) {
    const std::vector<sdk::PointMm> pts{{0, 0}, {1, 3}, {2, 6}};
    const auto out = tools::smooth(pts, 3);
    ASSERT_EQ(out.size(), 3U);
    EXPECT_NEAR(out[0].z, 1.5, 1e-9);
    EXPECT_NEAR(out[1].z, 3.0, 1e-9);
    EXPECT_NEAR(out[2].z, 4.5, 1e-9);
}
