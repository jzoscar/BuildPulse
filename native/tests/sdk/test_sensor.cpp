#include <gtest/gtest.h>

#include <memory>

#include "pulse/sdk/sensor.hpp"

using namespace pulse;
using namespace pulse::sdk;

namespace {

struct Fixture {
    SimulatedSensorTransport* sim = nullptr;
    std::unique_ptr<Sensor> sensor;

    Fixture() {
        auto transport = std::make_unique<SimulatedSensorTransport>("PS-2520", "SIM42", 0x06030007U);
        sim = transport.get();
        sensor = std::make_unique<Sensor>(std::move(transport));
    }
};

}  // namespace

TEST(Sensor, ConnectAndInfo) {
    Fixture f;
    ASSERT_TRUE(f.sensor->connect().ok());
    auto info = f.sensor->info();
    ASSERT_TRUE(info.ok()) << info.status().to_string();
    EXPECT_EQ(info.value().model, "PS-2520");
    EXPECT_EQ(info.value().serial, "SIM42");
    EXPECT_EQ(format_version(info.value().firmware_version), "6.3.7");
}

TEST(Sensor, StreamsProfilesWithIncreasingFrames) {
    Fixture f;
    ASSERT_TRUE(f.sensor->connect().ok());
    ASSERT_TRUE(f.sensor->start().ok());
    auto a = f.sensor->next_profile();
    auto b = f.sensor->next_profile();
    ASSERT_TRUE(a.ok() && b.ok());
    EXPECT_EQ(b.value().frame, a.value().frame + 1);
    EXPECT_EQ(a.value().x.size(), 64U);
    EXPECT_TRUE(f.sensor->stop().ok());
}

TEST(Sensor, DisconnectIsReported) {
    Fixture f;
    ASSERT_TRUE(f.sensor->connect().ok());
    f.sim->disconnect();
    auto info = f.sensor->info();
    EXPECT_EQ(info.status().code(), core::Code::disconnected);
    EXPECT_FALSE(f.sensor->connected());
}

TEST(Sensor, NoProfilesBeforeStart) {
    Fixture f;
    ASSERT_TRUE(f.sensor->connect().ok());
    EXPECT_EQ(f.sensor->next_profile(10).status().code(), core::Code::timeout);
}
