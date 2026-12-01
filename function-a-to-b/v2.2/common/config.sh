# Shared paths for the setup, preflight and capture entry points.
project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
python=${YR_V2_PYTHON:-${YR_V22_VENV:-$project/.venv}/bin/python}
export DATASYSTEM_CLIENT_LOG_DIR="${YR_V22_CLIENT_LOGS:-${XDG_STATE_HOME:-$HOME/.local/state}/yuanrong-v22/client-logs}"
native_runtime() {
    "$python" -c 'import sysconfig; from pathlib import Path; print(Path(sysconfig.get_path("platlib")) / "yr" / "fnruntime.cpython-311-x86_64-linux-gnu.so")'
}
check_runtime() {
    [[ $(uname -sm) == 'Linux x86_64' ]] &&
        printf '%s  %s\n' 520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a "$1" |
        sha256sum --check --status || {
            printf '%s\n' 'Runtime SHA-256 与正式实验不匹配，采集已阻断。' >&2
            return 1
        }
}
