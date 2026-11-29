#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Rebuild device/ramboot-overlay/lib/libgetrandom-compat.so from
# device/compat/getrandom-compat.c for the M7350 (ARMv7 hard-float, musl).
# Needs Zig (pip install ziglang); OpenWrt's armv7 toolchain works as well.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m ziglang cc -target arm-linux-musleabihf -mcpu=cortex_a7 -O2 -Wall -Wextra \
	-shared -fPIC -s -o device/ramboot-overlay/lib/libgetrandom-compat.so \
	device/compat/getrandom-compat.c
file device/ramboot-overlay/lib/libgetrandom-compat.so
