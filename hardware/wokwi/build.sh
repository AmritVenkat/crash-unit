#!/usr/bin/env bash
# Builds the Wokwi firmware and copies it next to diagram.json, wherever PlatformIO put it.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../../firmware"
pio run -e wokwi
src="${PLATFORMIO_BUILD_DIR:-.pio/build}/wokwi"
mkdir -p "$here/build"
cp "$src/firmware.bin" "$src/firmware.elf" "$here/build/"
echo "copied to $here/build/ - now start the simulator on hardware/wokwi/diagram.json"
