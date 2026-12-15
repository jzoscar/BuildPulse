#include "pulse/tools/measure.hpp"

#include <cmath>

namespace pulse::tools {

std::optional<StepResult> measure_step(const sdk::Profile& profile) {
    const auto points = sdk::to_millimetres(profile);
    if (points.size() < 4) {
        return std::nullopt;
    }
    std::size_t edge = 1;
    double largest = 0.0;
    for (std::size_t i = 1; i < points.size(); ++i) {
        const double jump = std::fabs(points[i].z - points[i - 1].z);
        if (jump > largest) {
            largest = jump;
            edge = i;
        }
    }
    double left = 0.0;
    double right = 0.0;
    for (std::size_t i = 0; i < edge; ++i) {
        left += points[i].z;
    }
    for (std::size_t i = edge; i < points.size(); ++i) {
        right += points[i].z;
    }
    left /= static_cast<double>(edge);
    right /= static_cast<double>(points.size() - edge);
    return StepResult{left, right, right - left, points[edge].x};
}

double flatness_mm(const sdk::Profile& profile) {
    const auto stats = sdk::compute_stats(profile);
    return stats.valid == 0 ? 0.0 : stats.max_z_mm - stats.min_z_mm;
}

std::vector<sdk::PointMm> smooth(const std::vector<sdk::PointMm>& points, std::size_t window) {
    if (window <= 1 || points.empty()) {
        return points;
    }
    const std::size_t half = window / 2;
    std::vector<sdk::PointMm> out;
    out.reserve(points.size());
    for (std::size_t i = 0; i < points.size(); ++i) {
        const std::size_t lo = i >= half ? i - half : 0;
        const std::size_t hi = std::min(points.size() - 1, i + half);
        double sum = 0.0;
        for (std::size_t k = lo; k <= hi; ++k) {
            sum += points[k].z;
        }
        out.push_back({points[i].x, sum / static_cast<double>(hi - lo + 1)});
    }
    return out;
}

}  // namespace pulse::tools
