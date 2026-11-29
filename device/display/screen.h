// SPDX-License-Identifier: GPL-2.0-only
#ifndef M7350_SCREEN_H
#define M7350_SCREEN_H

#include <stdint.h>

enum { WIDTH = 128, HEIGHT = 128, FRAME_SIZE = WIDTH * HEIGHT * 2, ROW_SIZE = 21 };
enum status_line { CONNECTION, SIGNAL, BATTERY, CHARGE, WIFI, TECHNOLOGY, STATUS_ROWS };
struct screen_status {
    char row[STATUS_ROWS][ROW_SIZE];
    unsigned signal_bars;
};

void draw_pattern(uint8_t frame[FRAME_SIZE]);
void draw_status(uint8_t frame[FRAME_SIZE], const struct screen_status *status);

#endif
