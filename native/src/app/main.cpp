#include <cstdio>
#include <iostream>
#include <iterator>
#include <memory>
#include <string>

#include "pulse/core/checksum.hpp"
#include "pulse/sdk/sensor.hpp"
#include "pulse/tools/measure.hpp"

namespace {

int run_crc(int argc, char** argv) {
    std::string input;
    if (argc > 2) {
        input = argv[2];
    } else {
        input.assign(std::istreambuf_iterator<char>(std::cin), {});
    }
    std::printf("%08x\n", static_cast<unsigned>(pulse::core::crc32(input)));
    return 0;
}

// Connects to the in-process simulated sensor, grabs a few profiles and measures them.
int run_demo() {
    using namespace pulse;
    sdk::Sensor sensor(std::make_unique<sdk::SimulatedSensorTransport>("PS-2520", "SIM0001",
                                                                       0x06030007U));
    if (auto s = sensor.connect(); !s.ok()) {
        std::fprintf(stderr, "connect: %s\n", s.to_string().c_str());
        return 1;
    }
    auto info = sensor.info();
    if (!info.ok()) {
        std::fprintf(stderr, "info: %s\n", info.status().to_string().c_str());
        return 1;
    }
    std::printf("sensor %s serial %s firmware %s\n", info.value().model.c_str(),
                info.value().serial.c_str(),
                sdk::format_version(info.value().firmware_version).c_str());
    if (auto s = sensor.start(); !s.ok()) {
        std::fprintf(stderr, "start: %s\n", s.to_string().c_str());
        return 1;
    }
    for (int i = 0; i < 3; ++i) {
        auto profile = sensor.next_profile();
        if (!profile.ok()) {
            std::fprintf(stderr, "profile: %s\n", profile.status().to_string().c_str());
            return 1;
        }
        const auto stats = sdk::compute_stats(profile.value());
        const auto step = tools::measure_step(profile.value());
        std::printf("frame %u: %zu valid, %zu invalid, step %.3f mm\n", profile.value().frame,
                    stats.valid, stats.invalid, step ? step->height_mm : 0.0);
    }
    return sensor.stop().ok() ? 0 : 1;
}

}  // namespace

// Usage: pulse crc <text> | pulse demo | pulse <text> (crc, kept for compatibility)
int main(int argc, char** argv) {
    const std::string command = argc > 1 ? argv[1] : "";
    if (command == "demo") {
        return run_demo();
    }
    if (command == "crc") {
        return run_crc(argc, argv);
    }
    std::string input;
    if (argc > 1) {
        input = argv[1];
    } else {
        input.assign(std::istreambuf_iterator<char>(std::cin), {});
    }
    std::printf("%08x\n", static_cast<unsigned>(pulse::core::crc32(input)));
    return 0;
}
