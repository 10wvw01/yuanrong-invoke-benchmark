#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/common/config.sh"
exec python3 "$project/common/preflight.py" "$project" "$python" "$DATASYSTEM_CLIENT_LOG_DIR" "$@"
