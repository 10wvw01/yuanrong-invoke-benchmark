#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: $0 NEW_OUTPUT_DIRECTORY [PACKAGED_CPP_SDK_DIRECTORY]" >&2
    exit 2
fi

here=$(cd "$(dirname "$0")" && pwd)
out=$(realpath -m "$1")
cpp_sdk=${2:-}
mkdir "$out"
mkdir "$out/dependencies" "$out/plugin"
cd "$here"
GOWORK=off GOTOOLCHAIN=local CGO_ENABLED=1 "${GO:-go}" build -buildmode=c-shared \
    -o "$out/dependencies/libv24_go.so" .
"${CXX:-g++}" -std=c++17 -O2 -Wall -Wextra -Werror -I"$out/dependencies" \
    bridge/local_check.cpp -L"$out/dependencies" -lv24_go -Wl,-rpath,'$ORIGIN/dependencies' -o "$out/local-check"
"$out/local-check"

if [[ -n $cpp_sdk ]]; then
    "${CXX:-g++}" -std=c++17 -O2 -fPIC -shared -I"$out/dependencies" -I"$cpp_sdk/include" \
        bridge/worker.cpp -L"$out/dependencies" -L"$cpp_sdk/lib" -lv24_go -lyr-api \
        -Wl,-rpath,'$ORIGIN/../dependencies' -o "$out/plugin/libv24_worker.so"
fi
