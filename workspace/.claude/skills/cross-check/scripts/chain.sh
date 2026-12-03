#!/usr/bin/env bash
set -u
if (( $# != 1 )); then
    printf '%s\n' 'Usage: bash chain.sh SPEC' >&2
    exit 2
fi
script_dir=$(cd -- "$(dirname -- "$${BASH_SOURCE[0]}")" && pwd) || exit 1
exec "$${CROSS_CHECK_PYTHON:-$script_dir/../../../../../_sys/env/venv/Scripts/python.exe}" -B "$script_dir/_chain.py" "$BASH" "$1"
