#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m ziglang cc -target arm-linux-musleabihf -mcpu=cortex_a7 -Os \
    -Wall -Wextra -Werror -static -s device/lte/m7350-data.c \
    -o device/ramboot-lte-overlay/usr/sbin/m7350-data
