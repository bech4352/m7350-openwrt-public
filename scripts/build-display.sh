#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
cd "$(dirname "$0")/.."
# Link against the musl already in the OpenWrt ARMv7 initramfs.
python3 -m ziglang build-exe -target arm-linux-musleabihf -mcpu=cortex_a7 \
    -O ReleaseSmall -dynamic -lc -fstrip -femit-bin=device/ramboot-display-overlay/usr/sbin/m7350-display \
    -cflags -Wall -Wextra -Werror -- device/display/m7350-display.c device/display/screen.c
