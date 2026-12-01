#include "yr/yr.h"
#include "libv24_go.h"

#include <cstdlib>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>
#include <unistd.h>

std::vector<std::string> Hello()
{
    const auto env = [](const char *key) {
        const char *value = std::getenv(key);
        return std::string(value ? value : "");
    };
    if (V24Hello() != 24) {
        throw std::runtime_error("Go Hello returned an unexpected result");
    }
    return {"hello from Go", std::to_string(getpid()), env("INSTANCE_ID"), env("YR_RUNTIME_ID")};
}

std::vector<YR::ObjectRef<std::string>> FunctionB(const std::vector<YR::ObjectRef<std::string>> &refs)
{
    if (refs.size() != 1) {
        throw std::runtime_error("FunctionB requires one input reference");
    }
    const auto input = YR::Get(refs.front(), 60);
    if (!input || input->size() != 10240) {
        throw std::runtime_error("FunctionB requires 10240 input bytes");
    }

    // The C ABI accepts mutable pointers. V24Transform only reads the input.
    auto *source = reinterpret_cast<uint8_t *>(input->data());
    std::string output(20480, '\0');
    int64_t total = 0;
    if (V24Transform(source, input->size(), reinterpret_cast<uint8_t *>(output.data()), output.size(), &total) != 0) {
        throw std::runtime_error("Go FunctionB rejected the input");
    }
    auto ref = YR::Put(output);
    std::vector<YR::ObjectRef<std::string>> result;
    result.emplace_back(std::move(ref));
    return result;
}

YR_INVOKE(Hello, FunctionB)
