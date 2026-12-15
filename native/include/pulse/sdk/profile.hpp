#pragma once

#include <cstdint>
#include <vector>

#include "pulse/core/status.hpp"

namespace pulse::sdk {

// A laser line profile: raw sensor counts plus the scale that turns them into millimetres.
// A z value of kInvalidRange marks a point where the sensor saw nothing.
constexpr std::int16_t kInvalidRange = INT16_MIN;

struct Profile {
    std::uint32_t frame = 0;
    double x_resolution_mm = 0.1;  // mm per x count
    double z_resolution_mm = 0.01; // mm per z count
    double z_offset_mm = 0.0;
    std::vector<std::int16_t> x;
    std::vector<std::int16_t> z;
};

struct PointMm {
    double x;
    double z;
};

struct ProfileStats {
    std::size_t valid = 0;
    std::size_t invalid = 0;
    double min_z_mm = 0.0;
    double max_z_mm = 0.0;
    double mean_z_mm = 0.0;
};

std::vector<std::uint8_t> serialize(const Profile& profile);
core::Result<Profile> parse_profile(const std::vector<std::uint8_t>& payload);

// Valid points only, in millimetres.
std::vector<PointMm> to_millimetres(const Profile& profile);
ProfileStats compute_stats(const Profile& profile);

// Deterministic synthetic profile: a flat surface with a step, plus `dropouts` invalid points.
Profile make_test_profile(std::uint32_t frame, std::size_t points, std::size_t dropouts);

}  // namespace pulse::sdk
