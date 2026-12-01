#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 3 ]]; then
    echo "Usage: $0 YUANRONG_GIT_REPO WHEEL_RUNTIME_SERVICE NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
source_repo=$(realpath "$1")
service=$(realpath "$2")
out=$(realpath -m "$3")
go_command=$(command -v "${GO:-go}")
export GOWORK=off GOTOOLCHAIN=local GOOS=linux GOARCH=amd64 GOAMD64=v1 CGO_ENABLED=1
export CGO_LDFLAGS="-L$service/go/bin"
[[ $("$go_command" env GOVERSION) == go1.24.1 ]]
revision=eb5bd9716f77e8fcf03227255587c5cfef6f1b6c
[[ $(git -C "$source_repo" rev-parse '0.10.0^{commit}') == "$revision" ]]
mkdir "$out"
mkdir -p "$out/service/go" "$out/plugin"
git -C "$source_repo" archive "$revision" api/go | tar -x -C "$out"
if [[ ${YR_V25_PATCHED:-0} == 1 ]]; then
    patch --directory="$out" -p1 < "$here/patches/posix-nested-completion.patch"
fi
for component in "$service"/*; do
    [[ ${component##*/} == go ]] || ln -s "$component" "$out/service/"
done
cp -a "$service/go/." "$out/service/go/"
cp -r "$here/driver" "$here/worker" "$here/poc" "$out/api/go/"
cd "$out/api/go"
"$go_command" env -json GOVERSION GOROOT GOMODCACHE GOOS GOARCH GOAMD64 CGO_ENABLED CC CGO_CFLAGS CGO_LDFLAGS GOFLAGS
"$go_command" build -p 2 -buildmode=pie -o "$out/goruntime" ./runtime
"$go_command" build -p 2 -buildmode=plugin -o "$out/plugin/hello.so" ./worker
"$go_command" build -p 2 -o "$out/driver" ./driver
mv "$out/goruntime" "$out/service/go/bin/goruntime"
