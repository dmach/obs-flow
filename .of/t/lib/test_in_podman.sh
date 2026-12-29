#!/bin/bash
# Rootless container runner for workbench verification scenarios using Podman
set -eo pipefail

testcase="${1:-}"
if [ -z "$testcase" ]; then
    echo "Usage: $0 <path/to/testcase.sh>" >&2
    exit 1
fi

if [ ! -f "$testcase" ]; then
    echo "Error: Test file '$testcase' not found." >&2
    exit 1
fi

if ! command -v podman >/dev/null 2>&1; then
    echo "Error: rootless podman is required to run the Étalon reference container." >&2
    echo "Install podman on your host (e.g. 'zypper in podman' or 'apt install podman')." >&2
    exit 1
fi

thisdir="$(dirname "$(realpath "${BASH_SOURCE[0]}")")"
project_root="$(git -C "$thisdir" rev-parse --show-toplevel 2>/dev/null || (cd "$thisdir/../../.." && pwd -P))"

basename="$(basename "$testcase")"
ident="of.etalon"
containername="$ident.${basename,,}"
containername="${containername//:/_}"

dockerfile="$thisdir/Dockerfile.etalon"

cleanup() {
    podman stop -t 0 "$containername" >/dev/null 2>&1 || true
}
trap cleanup INT TERM EXIT
podman rm -f "$containername" >/dev/null 2>&1 || true

echo "--- 1. Building test container image ($ident.image) ---"
podman build -t "$ident.image" -f "$dockerfile" "$thisdir"

echo "--- 2. Starting test container ($containername) ---"
podman run --userns "keep-id:uid=$(id -u),gid=$(id -g)" --rm --name "$containername" -d \
    -v "$project_root":/opt/project \
    -w /opt/project \
    "$ident.image"

# Wait for container startup
counter=1
until [ $counter -gt 10 ]; do
    sleep 0.2
    podman exec "$containername" pwd >/dev/null 2>&1 && break
    ((counter++))
done

rel_testcase="$(realpath --relative-to="$project_root" "$testcase")"
echo "--- 3. Executing test inside container ($basename) ---"
podman exec \
    -e TESTCASE="$testcase" \
    -e OF_INSTANCES_DIR=/opt/project/.of/instances/etalon \
    -e UV_PROJECT_ENVIRONMENT=/opt/project/.of/instances/etalon/venv \
    -i "$containername" \
    bash "/opt/project/$rel_testcase"

echo "--- Test $basename completed successfully in container! ---"
