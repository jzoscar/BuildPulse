#pragma once

#include <optional>
#include <vector>

#include "pulse/sdk/profile.hpp"

namespace pulse::tools {

// Measurement tools that run on a profile (the "tools" layer on top of the SDK).

struct StepResult {
    double left_mm;    // mean height left of the edge
    double right_mm;   // mean height right of the edge
    double height_mm;  // right - left
    double edge_x_mm;  // x of the largest jump
};

// Finds the largest height jump between neighbouring valid points and measures the step.
// Empty when the profile has fewer than 4 valid points.
std::optional<StepResult> measure_step(const sdk::Profile& profile);

// Peak-to-valley height of the valid points, in mm.
double flatness_mm(const sdk::Profile& profile);

// Moving average over `window` valid points (window must be odd and >= 1).
std::vector<sdk::PointMm> smooth(const std::vector<sdk::PointMm>& points, std::size_t window);

}  // namespace pulse::tools
