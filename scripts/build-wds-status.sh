#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
cd "$(dirname "$0")/.."
# Static musl lets the same probe run on stock (glibc) and OpenWrt.
python3 -m ziglang cc -target arm-linux-musleabihf -mcpu=cortex_a7 -Os \
    -Wall -Wextra -Werror -static -s -o device/ramboot-overlay/usr/sbin/m7350-wds-status \
    device/lte/m7350-wds-status.c
