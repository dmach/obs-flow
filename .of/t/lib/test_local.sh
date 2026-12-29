#!/bin/bash
# Local host runner for workbench verification scenarios
set -eo pipefail

thisdir="$(dirname "$(realpath "${BASH_SOURCE[0]}")")"
project_root="$(git -C "$thisdir" rev-parse --show-toplevel 2>/dev/null || (cd "$thisdir/../../.." && pwd -P))"

testcase="${1:-}"
if [ -z "$testcase" ]; then
    echo "Usage: $0 <path/to/testcase.sh>" >&2
    exit 1
fi

if [ ! -f "$testcase" ]; then
    echo "Error: Test file '$testcase' not found." >&2
    exit 1
fi

abs_testcase="$(cd "$(dirname "$testcase")" && pwd)/$(basename "$testcase")"

cd "$project_root"
exec bash "$abs_testcase"
