#include "libv24_go.h"

#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>

int main()
{
    std::array<uint8_t, 10240> input{};
    std::array<uint8_t, 20480> output{};
    for (size_t i = 0; i < input.size(); ++i) {
        input[i] = static_cast<uint8_t>(32 + i % 95);
    }
    const auto original = input;
    int64_t total = 0;
    if (V24Hello() != 24 ||
        V24Transform(input.data(), input.size(), output.data(), output.size(), &total) != 0 ||
        total != 200010000 || input != original ||
        !std::equal(original.begin(), original.end(), output.begin()) ||
        !std::all_of(output.begin() + input.size(), output.end(), [](uint8_t byte) { return byte == 'B'; })) {
        std::cerr << "C++ → Go SO correctness check failed\n";
        return 1;
    }
    if (V24Transform(input.data(), input.size() - 1, output.data(), output.size(), &total) != 1) {
        return 1;
    }
    input.front() = 0x80;
    if (V24Transform(input.data(), input.size(), output.data(), output.size(), &total) != 2) {
        return 1;
    }
    std::cout << "C++ → Go SO passed: 10240 → 20480 bytes, sum=" << total << '\n';
}
