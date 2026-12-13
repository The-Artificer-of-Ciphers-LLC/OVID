#!/usr/bin/env bash
# Stage OVID ARM integration files for Docker deployment and extract
# ARM's original identify.py if not already present.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${ARM_OVID_DIR:-/home/arm/ovid}"
ARM_IMAGE="${ARM_IMAGE:-automaticrippingmachine/automatic-ripping-machine:latest}"
REFRESH_ORIGINAL=false

for arg in "$@"; do
    case "$arg" in
        --refresh-original)
            REFRESH_ORIGINAL=true
            ;;
        -h|--help)
            echo "Usage: $0 [--refresh-original]"
            echo "Stages OVID ARM files into \${ARM_OVID_DIR:-/home/arm/ovid}."
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 1
            ;;
    esac
done

mkdir -p "$TARGET_DIR" "${TARGET_DIR}/state"

for file in identify.py identify_ovid.py pending_queue.py post_rip.py entrypoint_wrapper.sh; do
    cp -f "${SCRIPT_DIR}/${file}" "${TARGET_DIR}/${file}"
done

chmod 755 "${TARGET_DIR}/entrypoint_wrapper.sh"

ORIGINAL_PATH="${TARGET_DIR}/identify_original.py"
if [ "$REFRESH_ORIGINAL" = true ] || [ ! -f "$ORIGINAL_PATH" ]; then
    if command -v docker >/dev/null 2>&1; then
        echo "[ovid-arm-install] Extracting identify.py from ${ARM_IMAGE}..."
        cid="$(docker create "$ARM_IMAGE")"
        trap 'docker rm -f "$cid" >/dev/null 2>&1 || true' EXIT
        docker cp "${cid}:/opt/arm/arm/ripper/identify.py" "$ORIGINAL_PATH"
        docker rm -f "$cid" >/dev/null 2>&1 || true
        trap - EXIT
    else
        echo "[ovid-arm-install] WARNING: docker not found; copy identify_original.py manually to $ORIGINAL_PATH" >&2
    fi
fi

echo "[ovid-arm-install] Staged OVID ARM files in ${TARGET_DIR}"
