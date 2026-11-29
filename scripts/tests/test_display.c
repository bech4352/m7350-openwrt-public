// SPDX-License-Identifier: GPL-2.0-only
#define main display_main
#include "../../device/display/m7350-display.c"
#undef main
#include <assert.h>

static void check_pattern(void)
{
    uint8_t guarded[1 + FRAME_SIZE + 1];
    memset(guarded, 0xa5, sizeof(guarded));
    uint8_t *pixels = guarded + 1;
    draw_pattern(pixels);
    const uint8_t bars[][2] = {{0xf8,0}, {7,0xe0}, {0,0x1f}, {0xff,0xff}};
    for (unsigned y = 44; y < 96; y++)
        for (unsigned x = 0; x < WIDTH; x++)
            assert(!memcmp(pixels + 2 * (WIDTH * y + x), bars[x / 32], 2));
    // The label is above the bars and the bottom right pixel is black.
    assert(pixels[2 * (WIDTH * 16 + 23)] == 0xff);
    assert(pixels[FRAME_SIZE - 2] == 0 && pixels[FRAME_SIZE - 1] == 0);
    draw_status(pixels, &unknown);
    uint8_t first[FRAME_SIZE];
    memcpy(first, pixels, sizeof(first));
    struct screen_status connected = { .row = {"CONNECTED", "RSRP -109 dBm", "BATTERY ~50%", "CHARGING", "WI-FI OFF", "LTE"} };
    draw_status(pixels, &connected);
    for (size_t i = 0; i < STATUS_ROWS; i++) {
        const size_t starts[] = {42,63,85,97,115,8};
        size_t pos = 2 * WIDTH * starts[i];
        assert(memcmp(first + pos, pixels + pos, 2 * WIDTH * 7));
    }
    assert(guarded[0] == 0xa5 && guarded[sizeof(guarded)-1] == 0xa5);
}

static void check_signal_bars(void)
{
    uint8_t pixels[FRAME_SIZE], first[FRAME_SIZE];
    struct screen_status status = unknown;
    strcpy(status.row[SIGNAL], "RSRP -106 dBm");
    for (unsigned level = 0; level <= 4; level++) {
        status.signal_bars = level;
        draw_status(pixels, &status);
        if (!level) memcpy(first, pixels, sizeof(first));
        // A filled bar has the same colour at its edge and centre. An empty
        // bar has a visible outline with the page background in the centre.
        for (unsigned i = 0; i < 4; i++) {
            unsigned x = 94 + 8 * i, y = 71 - (4 + 3 * i);
            size_t edge = 2 * (y * WIDTH + x);
            size_t centre = 2 * ((y + 1) * WIDTH + x + 1);
            assert(memcmp(pixels + edge, pixels, 2) != 0);
            assert((memcmp(pixels + edge, pixels + centre, 2) == 0) == (i < level));
            assert((memcmp(pixels + centre, pixels, 2) == 0) == (i >= level));
        }
        for (unsigned y = 58; y <= 70; y++)
            assert(!memcmp(first + 2 * y * WIDTH, pixels + 2 * y * WIDTH, 2 * 94));
    }
}

static void check_key(void)
{
    struct button b = { .down = -1 };
    // M7350 v5 capture in EFF Rayhunter's key_input.rs, down then up.
    struct input_event e = {.type = EV_KEY, .code = KEY_POWER, .value = 1};
    e.input_event_sec = 0x096c57;
    e.input_event_usec = 0x03fb7c;
    assert(!short_press(&b, &e));
    e.value = 2;
    assert(!short_press(&b, &e)); // autorepeat
    e.value = 0;
    e.input_event_usec = 0x05151b;
    assert(short_press(&b, &e));
    assert(!short_press(&b, &e)); // stray release
    e.value = 1;
    assert(!short_press(&b, &e));
    e.input_event_sec += 2;
    e.value = 0;
    assert(!short_press(&b, &e)); // long press
    e.value = 1;
    assert(!short_press(&b, &e));
    struct input_event drop = {.type = EV_SYN, .code = SYN_DROPPED};
    assert(!short_press(&b, &drop));
    assert(!short_press(&b, &e));
    e.value = 0;
    assert(!short_press(&b, &e));
    drop.code = SYN_REPORT;
    assert(!short_press(&b, &drop));
    assert(!short_press(&b, &e));
    e.code = KEY_MENU;
    e.value = 1;
    assert(!short_press(&b, &e));
    e.value = 0;
    assert(!short_press(&b, &e));
}

int main(void)
{
    struct screen_status s;
    char valid[] = "CONNECTED\nRSRP -109 dBm\nBATTERY ~50%\nCHARGING\nWI-FI OFF\nLTE\n";
    char truncated[] = "CONNECTED\nRSRP -109 dBm\n", extra[] = "A\nB\nC\nD\nE\nF\nG\n";
    char too_long[] = "123456789012345678901\nB\nC\nD\nE\nF\n";
    assert(parse_sample(valid, &s) && !strcmp(s.row[4], "WI-FI OFF"));
    assert(s.signal_bars == 0);
    char graded[] = "CONNECTED\nRSRP -106 dBm\nBATTERY ~50%\nCHARGING\nWI-FI ON   2 CLIENTS\nLTE\n2\n";
    assert(parse_sample(graded, &s) && s.signal_bars == 2 && !strcmp(s.row[WIFI], "WI-FI ON   2 CLIENTS"));
    char invalid_bars[] = "A\nB\nC\nD\nE\nF\n5\n";
    assert(!parse_sample(invalid_bars, &s));
    assert(!parse_sample(truncated, &s) && !parse_sample(extra, &s) && !parse_sample(too_long, &s));
    check_pattern();
    check_signal_bars();
    check_key();
    puts("M7350 colour order, status rows, signal bars and power button passed");
    return 0;
}
