// Local compatibility shim for the reviewed Linux x86-64 DataSystem 0.10.0 wheel.
// The upstream fix delays metrics initialization. Here we initialize its log flag
// before the existing call so the installed SDK and its control flow stay intact.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <link.h>
#include <string>
#include <unistd.h>

namespace {
[[noreturn]] void fail(const char *reason)
{
    std::fprintf(stderr, "V2 DataSystem log setup: %s\n", reason);
    std::abort();
}

const char *log_directory()
{
    return std::getenv("YR_V2_DS_LOG_DIR");
}
} // namespace

extern "C" int setenv(const char *name, const char *value, int overwrite) noexcept
{
    using Setenv = int (*)(const char *, const char *, int);
    static const auto original = reinterpret_cast<Setenv>(dlsym(RTLD_NEXT, "setenv"));
    if (original == nullptr) {
        fail("cannot resolve setenv");
    }
    const char *directory = log_directory();
    if (directory != nullptr && std::strcmp(name, "DATASYSTEM_CLIENT_LOG_DIR") == 0) {
        return original(name, directory, 1);
    }
    return original(name, value, overwrite);
}

extern "C" void yr_v2_configure_datasystem(const char *path, const char *directory)
{
    void *library = dlopen(path, RTLD_NOW | RTLD_NOLOAD);
    if (library == nullptr) {
        fail("cannot locate reviewed DataSystem library");
    }
    link_map *mapping = nullptr;
    if (dlinfo(library, RTLD_DI_LINKMAP, &mapping) != 0 || mapping == nullptr
        || directory[0] != '/' || access(directory, W_OK | X_OK) != 0) {
        fail("missing flag or writable log directory");
    }
    // Local BSS symbol _ZN10datasystem3flS13FLAGS_log_dirB5cxx11E in
    // fnruntime SHA-256 520438c6...64a, located with nm and checked at launch.
    constexpr auto ds_log_flag_offset = 0x2555040;
    auto *flag = reinterpret_cast<std::string *>(mapping->l_addr + ds_log_flag_offset);
    flag->assign(directory);
    dlclose(library);
}
