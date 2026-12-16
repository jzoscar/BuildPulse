#include <gtest/gtest.h>

#include "pulse/sdk/message.hpp"

using namespace pulse;
using namespace pulse::sdk;

TEST(Message, RoundTrip) {
    Message m{MessageType::info, {1, 2, 3, 4, 5}};
    const auto bytes = encode(m);
    ASSERT_EQ(bytes.size(), kHeaderSize + 5);
    std::size_t consumed = 0;
    auto decoded = decode(bytes, consumed);
    ASSERT_TRUE(decoded.ok()) << decoded.status().to_string();
    EXPECT_EQ(consumed, bytes.size());
    EXPECT_EQ(decoded.value().type, MessageType::info);
    EXPECT_EQ(decoded.value().payload, m.payload);
}

TEST(Message, PartialBufferAsksForMore) {
    auto bytes = encode({MessageType::profile, std::vector<std::uint8_t>(100, 7)});
    bytes.resize(50);
    std::size_t consumed = 0;
    auto decoded = decode(bytes, consumed);
    EXPECT_EQ(decoded.status().code(), core::Code::out_of_range);
    EXPECT_EQ(consumed, 0U);
}

TEST(Message, CorruptPayloadFailsCrc) {
    auto bytes = encode({MessageType::profile, {9, 9, 9}});
    bytes.back() ^= 0xFF;
    std::size_t consumed = 0;
    EXPECT_EQ(decode(bytes, consumed).status().code(), core::Code::checksum_mismatch);
}

TEST(Message, BadMagic) {
    auto bytes = encode({MessageType::hello, {}});
    bytes[0] = 0;
    std::size_t consumed = 0;
    EXPECT_EQ(decode(bytes, consumed).status().code(), core::Code::bad_format);
}

TEST(Message, TwoMessagesBackToBack) {
    auto a = encode({MessageType::start, {}});
    const auto b = encode({MessageType::stop, {1}});
    a.insert(a.end(), b.begin(), b.end());
    std::size_t consumed = 0;
    auto first = decode(a, consumed);
    ASSERT_TRUE(first.ok());
    EXPECT_EQ(first.value().type, MessageType::start);
    EXPECT_EQ(consumed, kHeaderSize);
}
