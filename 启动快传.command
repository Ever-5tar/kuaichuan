#!/bin/bash
set -eu
HERE="$(cd -- "$(dirname -- "$0")" && pwd -P)"
PYTHON="${KC_PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo '快传需要 Python 3.9 或更高版本。安装后请重新启动。' >&2
    exit 1
fi
exec "$PYTHON" -B "$HERE/src/kuaichuan-server.py" --home "$HERE/.kuaichuan" --background --open "$@"
