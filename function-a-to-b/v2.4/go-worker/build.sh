#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 2 ]]; then
    echo "Usage: $0 YUANRONG_SOURCE_REPO NEW_POC_DIRECTORY" >&2
    exit 2
fi

here=$(cd "$(dirname "$0")" && pwd)
source_repo=$(realpath "$1")
out=$(realpath -m "$2")
go_command=${GO:-go}
if [[ $("$go_command" env GOVERSION) != go1.24.1 ]]; then
    echo "Use the installed worker's compiler version, Go 1.24.1." >&2
    exit 2
fi
mkdir "$out"
mkdir "$out/plugin" "$out/executor-meta"
git -C "$source_repo" archive 0.10.0 api/go | tar -x -C "$out"
cp "$here/actor/hello.go" "$out/actor.go"
module="$out/api/go"
mkdir "$module/v24poc"
cp "$here/posix/hello.go" "$module/v24poc/hello.go"

export GOWORK=off GOTOOLCHAIN=local CGO_ENABLED=1
"$go_command" build -buildmode=plugin -o "$out/plugin/hello.so" "$out/actor.go"
cd "$module"
"$go_command" build -buildmode=plugin -o "$out/plugin/posix.so" ./v24poc

# The wheel's Go package fingerprints include source paths from its build worker.
modcache=$("$go_command" env GOMODCACHE)
ci_checkout=/home/jenkins/agent/workspace/openyuanrong/openeuler22_release_compile_x86_64/yuanrong
CC='gcc -fstack-protector-strong -D_FORTIFY_SOURCE=2 -O2' "$go_command" build \
    -gcflags="all=-trimpath=$modcache=>/opt/buildtools/go_workspace/pkg/mod;$out=>$ci_checkout" \
    -buildmode=plugin -o "$out/plugin/posix-cc.so" ./v24poc

python3 "$here/metadata.py" "$out"
