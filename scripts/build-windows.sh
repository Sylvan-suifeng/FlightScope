#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
entry="$(wslpath -w "$PWD/scripts/windows.py")"
if [ -n "$(printenv WIN_PYTHON || true)" ]; then
    exec "$WIN_PYTHON" "$entry" build
fi
for version in 3.10 3.11 3.12; do
    if py.exe "-$version" -V >/dev/null 2>&1; then
        exec py.exe "-$version" "$entry" build
    fi
done
exec python.exe "$entry" build
