// SPDX-License-Identifier: GPL-2.0-only
#include "screen.h"
#include <stddef.h>

enum { BLACK = 0x0000, WHITE = 0xffff, RED = 0xf800, GREEN = 0x07e0, BLUE = 0x001f,
       BACKGROUND = 0x0863, AQUA = 0x7f9d, MUTED = 0xbdf7, BAR_OUTLINE = 0x63ae };

// Five columns per glyph. Bit zero is the top pixel.
static const uint8_t glyphs[][5] = {
    [' '] = {0}, ['-'] = {8,8,8,8,8}, ['~'] = {8,4,8,16,8},
    ['%'] = {0x23,0x13,8,0x64,0x62},
    ['0'] = {0x3e,0x51,0x49,0x45,0x3e}, ['1'] = {0,0x42,0x7f,0x40,0},
    ['2'] = {0x42,0x61,0x51,0x49,0x46}, ['3'] = {0x21,0x41,0x45,0x4b,0x31},
    ['4'] = {0x18,0x14,0x12,0x7f,0x10}, ['5'] = {0x27,0x45,0x45,0x45,0x39},
    ['6'] = {0x3c,0x4a,0x49,0x49,0x30}, ['7'] = {1,0x71,9,5,3},
    ['8'] = {0x36,0x49,0x49,0x49,0x36}, ['9'] = {6,0x49,0x49,0x29,0x1e},
    ['A'] = {0x7e,9,9,9,0x7e}, ['B'] = {0x7f,0x49,0x49,0x49,0x36},
    ['C'] = {0x3e,0x41,0x41,0x41,0x22}, ['D'] = {0x7f,0x41,0x41,0x22,0x1c},
    ['E'] = {0x7f,0x49,0x49,0x49,0x41}, ['F'] = {0x7f,9,9,9,1},
    ['G'] = {0x3e,0x41,0x49,0x49,0x7a}, ['H'] = {0x7f,8,8,8,0x7f},
    ['I'] = {0,0x41,0x7f,0x41,0}, ['J'] = {0x20,0x40,0x41,0x3f,1},
    ['K'] = {0x7f,8,0x14,0x22,0x41}, ['L'] = {0x7f,0x40,0x40,0x40,0x40},
    ['M'] = {0x7f,2,0x0c,2,0x7f}, ['N'] = {0x7f,4,8,0x10,0x7f},
    ['O'] = {0x3e,0x41,0x41,0x41,0x3e}, ['P'] = {0x7f,9,9,9,6},
    ['Q'] = {0x3e,0x41,0x51,0x21,0x5e}, ['R'] = {0x7f,9,0x19,0x29,0x46},
    ['S'] = {0x46,0x49,0x49,0x49,0x31}, ['T'] = {1,1,0x7f,1,1},
    ['U'] = {0x3f,0x40,0x40,0x40,0x3f}, ['V'] = {0x1f,0x20,0x40,0x20,0x1f},
    ['W'] = {0x7f,0x20,0x18,0x20,0x7f}, ['X'] = {0x63,0x14,8,0x14,0x63},
    ['Y'] = {3,4,0x78,4,3}, ['Z'] = {0x61,0x51,0x49,0x45,0x43},
    ['d'] = {0x38,0x44,0x44,0x48,0x7f}, ['e'] = {0x38,0x54,0x54,0x54,0x18},
    ['m'] = {0x7c,4,0x18,4,0x78}, ['n'] = {0x7c,8,4,4,0x78},
    ['p'] = {0x7c,0x14,0x14,0x14,8}, ['r'] = {0x7c,8,4,4,8}, ['t'] = {4,0x3f,0x44,0x40,0x20}
};

static void rect(uint8_t *frame, unsigned x, unsigned y, unsigned w, unsigned h, uint16_t color)
{
    for (unsigned row = y; row < y + h; row++) {
        for (unsigned col = x; col < x + w; col++) {
            size_t i = 2 * (row * WIDTH + col);
            frame[i] = color >> 8;
            frame[i + 1] = (uint8_t)color;
        }
    }
}

static void text(uint8_t *frame, unsigned x, unsigned y, const char *s, unsigned scale, uint16_t color)
{
    for (; *s && x + 5 * scale <= WIDTH; s++, x += 6 * scale) {
        unsigned ch = (unsigned char)*s;
        if (ch >= sizeof(glyphs) / sizeof(glyphs[0])) continue;
        for (unsigned col = 0; col < 5; col++)
            for (unsigned row = 0; row < 7; row++)
                if (glyphs[ch][col] & (1u << row))
                    rect(frame, x + col * scale, y + row * scale, scale, scale, color);
    }
}

void draw_pattern(uint8_t frame[FRAME_SIZE])
{
    static const uint16_t colors[] = { RED, GREEN, BLUE, WHITE };
    rect(frame, 0, 0, WIDTH, HEIGHT, BLACK);
    text(frame, 23, 14, "OpenWrt", 2, WHITE);
    for (unsigned i = 0; i < 4; i++) {
        char label[] = { "RGBW"[i], 0 };
        rect(frame, i * 32, 44, 32, 52, colors[i]);
        text(frame, i * 32 + 11, 103, label, 2, WHITE);
    }
}

static void draw_signal_bars(uint8_t *frame, unsigned filled)
{
    for (unsigned i = 0; i < 4; i++) {
        unsigned x = 94 + i * 8, height = 4 + i * 3;
        unsigned y = 71 - height;
        rect(frame, x, y, 5, height, i < filled ? AQUA : BAR_OUTLINE);
        if (i >= filled)
            rect(frame, x + 1, y + 1, 3, height - 2, BACKGROUND);
    }
}

void draw_status(uint8_t frame[FRAME_SIZE], const struct screen_status *status)
{
    rect(frame, 0, 0, WIDTH, HEIGHT, BACKGROUND);
    text(frame, 5, 4, "OpenWrt", 2, WHITE);
    text(frame, 92, 8, status->row[TECHNOLOGY], 1, AQUA);
    rect(frame, 0, 23, WIDTH, 1, AQUA);
    text(frame, 5, 30, "MOBILE DATA", 1, AQUA);
    text(frame, 5, 42, status->row[CONNECTION], 2, WHITE);
    text(frame, 5, 63, status->row[SIGNAL], 1, MUTED);
    draw_signal_bars(frame, status->signal_bars);
    rect(frame, 5, 77, 118, 1, MUTED);
    text(frame, 5, 85, status->row[BATTERY], 1, WHITE);
    text(frame, 5, 97, status->row[CHARGE], 1, MUTED);
    text(frame, 5, 115, status->row[WIFI], 1, AQUA);
}
