#include "pulse/sdk/profile.hpp"

#include <algorithm>
#include <string>

#include "pulse/core/buffer.hpp"

namespace pulse::sdk {

using core::Code;

std::vector<std::uint8_t> serialize(const Profile& profile) {
    core::ByteWriter w;
    w.put_u32(profile.frame);
    w.put_f64(profile.x_resolution_mm);
    w.put_f64(profile.z_resolution_mm);
    w.put_f64(profile.z_offset_mm);
    w.put_u32(static_cast<std::uint32_t>(profile.x.size()));
    for (std::size_t i = 0; i < profile.x.size(); ++i) {
        w.put_i16(profile.x[i]);
        w.put_i16(profile.z[i]);
    }
    return w.bytes();
}

core::Result<Profile> parse_profile(const std::vector<std::uint8_t>& payload) {
    core::ByteReader r(payload);
    Profile p;
    auto frame = r.get_u32();
    auto xres = r.get_f64();
    auto zres = r.get_f64();
    auto zoff = r.get_f64();
    auto count = r.get_u32();
    if (!count.ok()) {
        return core::Status{Code::bad_format, "profile header truncated"};
    }
    if (r.remaining() != static_cast<std::size_t>(count.value()) * 4) {
        return core::Status{Code::bad_format, "profile says " + std::to_string(count.value()) +
                                                  " points, payload holds " +
                                                  std::to_string(r.remaining() / 4)};
    }
    p.frame = frame.value();
    p.x_resolution_mm = xres.value();
    p.z_resolution_mm = zres.value();
    p.z_offset_mm = zoff.value();
    p.x.reserve(count.value());
    p.z.reserve(count.value());
    for (std::uint32_t i = 0; i < count.value(); ++i) {
        p.x.push_back(r.get_i16().value());
        p.z.push_back(r.get_i16().value());
    }
    return p;
}

std::vector<PointMm> to_millimetres(const Profile& profile) {
    std::vector<PointMm> points;
    points.reserve(profile.x.size());
    for (std::size_t i = 0; i < profile.x.size(); ++i) {
        if (profile.z[i] == kInvalidRange) {
            continue;
        }
        points.push_back({profile.x[i] * profile.x_resolution_mm,
                          profile.z[i] * profile.z_resolution_mm + profile.z_offset_mm});
    }
    return points;
}

ProfileStats compute_stats(const Profile& profile) {
    ProfileStats stats;
    const auto points = to_millimetres(profile);
    stats.valid = points.size();
    stats.invalid = profile.z.size() - points.size();
    if (points.empty()) {
        return stats;
    }
    double sum = 0.0;
    stats.min_z_mm = points.front().z;
    stats.max_z_mm = points.front().z;
    for (const auto& p : points) {
        stats.min_z_mm = std::min(stats.min_z_mm, p.z);
        stats.max_z_mm = std::max(stats.max_z_mm, p.z);
        sum += p.z;
    }
    stats.mean_z_mm = sum / static_cast<double>(points.size());
    return stats;
}

Profile make_test_profile(std::uint32_t frame, std::size_t points, std::size_t dropouts) {
    Profile p;
    p.frame = frame;
    p.z_offset_mm = 50.0;
    for (std::size_t i = 0; i < points; ++i) {
        p.x.push_back(static_cast<std::int16_t>(i));
        // Flat at 1.00 mm, a 2.50 mm step on the second half.
        p.z.push_back(static_cast<std::int16_t>(i < points / 2 ? 100 : 350));
    }
    // Spread the dropouts evenly, never on the same point twice.
    for (std::size_t k = 0; k < dropouts && k < points; ++k) {
        p.z[(k * points) / std::max<std::size_t>(dropouts, 1)] = kInvalidRange;
    }
    return p;
}

}  // namespace pulse::sdk
