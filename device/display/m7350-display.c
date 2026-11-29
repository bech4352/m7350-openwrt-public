// SPDX-License-Identifier: GPL-2.0-only
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <linux/fb.h>
#include <linux/input.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "screen.h"

// TP-Link v5 recovery_color_oled.c and the s90319fb extensions in fbmem.c.
enum { FLUSH_RECT = 0x4619, SET_BACKLIGHT = 0x461a, SET_PANEL = 0x461b };
enum { PATTERN_MS = 8000, REFRESH_MS = 10000, IDLE_MS = 45000, SAMPLE_TIMEOUT_MS = 8000 };
enum page { PATTERN, STATUS, ASLEEP };
static const struct screen_status unknown = { .row = {"--", "SIGNAL --", "BATTERY --", "--", "WI-FI --", "--"} };
static uint8_t frame[FRAME_SIZE];
static volatile sig_atomic_t stopping;

static int64_t now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static int open_panel(void)
{
    int fd = open("/dev/fb0", O_RDWR | O_CLOEXEC);
    if (fd < 0) return -1;
    struct fb_fix_screeninfo fix;
    struct fb_var_screeninfo var;
    if (ioctl(fd, FBIOGET_FSCREENINFO, &fix) == 0 && ioctl(fd, FBIOGET_VSCREENINFO, &var) == 0) {
        if (!strncmp(fix.id, "s90319fb", sizeof(fix.id)) && var.xres == WIDTH && var.yres == HEIGHT &&
            var.bits_per_pixel == 16 && !var.xoffset && !var.yoffset &&
            fix.line_length == WIDTH * 2 && fix.smem_len >= FRAME_SIZE) return fd;
        fprintf(stderr, "Unsupported framebuffer %.16s, %ux%u, %u bpp, stride %u\n",
                fix.id, var.xres, var.yres, var.bits_per_pixel, fix.line_length);
        errno = ENODEV;
    }
    close(fd);
    return -1;
}

static int present(int fd)
{
    struct fb_fillrect rect = { .width = WIDTH, .height = HEIGHT, .color = 0xffff };
    size_t pos = 0;
    while (pos < sizeof(frame)) {
        ssize_t n = pwrite(fd, frame + pos, sizeof(frame) - pos, (off_t)pos);
        if (n < 0 && errno == EINTR) continue;
        if (n == 0) errno = EIO;
        if (n <= 0) return -1;
        pos += n;
    }
    return ioctl(fd, FLUSH_RECT, &rect);
}

static int wake_panel(int fd, enum page page)
{
    unsigned long on = 1;
    if (ioctl(fd, SET_PANEL, &on) < 0) return -1;
    if (page == PATTERN) draw_pattern(frame);
    else draw_status(frame, &unknown);
    if (present(fd) < 0) return -1;
    return ioctl(fd, SET_BACKLIGHT, &on);
}

static int sleep_panel(int fd)
{
    unsigned long off = 0;
    int light = ioctl(fd, SET_BACKLIGHT, &off);
    int panel = ioctl(fd, SET_PANEL, &off);
    return light < 0 ? light : panel;
}

static int open_power_key(void)
{
    glob_t paths = {0};
    int chosen = -1;
    const char *chosen_path = NULL;
    if (glob("/dev/input/event[0-9]*", 0, NULL, &paths) == 0) {
        for (size_t i = 0; i < paths.gl_pathc; i++) {
            unsigned char bits[KEY_POWER / 8 + 1] = {0};
            int fd = open(paths.gl_pathv[i], O_RDONLY | O_NONBLOCK | O_CLOEXEC);
            if (fd < 0) continue;
            if (ioctl(fd, EVIOCGBIT(EV_KEY, sizeof(bits)), bits) >= 0 &&
                (bits[KEY_POWER / 8] & (1u << (KEY_POWER % 8)))) {
                // Prefer the v5 PMIC if another input device also advertises power.
                char name[64] = {0};
                bool pmic = ioctl(fd, EVIOCGNAME(sizeof(name)), name) > 0 && !strcmp(name, "qpnp_pon");
                if (chosen < 0 || pmic) {
                    if (chosen >= 0) close(chosen);
                    chosen = fd;
                    chosen_path = paths.gl_pathv[i];
                    if (pmic) break;
                    continue;
                }
            }
            close(fd);
        }
    }
    if (chosen >= 0) {
        int clock = CLOCK_MONOTONIC;
        ioctl(chosen, EVIOCSCLOCKID, &clock);
        fprintf(stderr, "Display wake key on %s\n", chosen_path);
    }
    globfree(&paths);
    return chosen;
}

// The stock ARM kernel emits a 16-byte event with a 32-bit timeval, including
// when userspace uses 64-bit time_t. Linux UAPI headers select the wire layout.
_Static_assert(sizeof(long) != 4 || sizeof(struct input_event) == 16, "v5 evdev ABI");

struct button { int64_t down; bool dropped; };

static bool short_press(struct button *button, const struct input_event *event)
{
    if (event->type == EV_SYN) {
        if (event->code == SYN_DROPPED) {
            button->dropped = true;
            button->down = -1;
        } else if (event->code == SYN_REPORT) button->dropped = false;
        return false;
    }
    if (button->dropped || event->type != EV_KEY || event->code != KEY_POWER) return false;
    int64_t t = (int64_t)event->input_event_sec * 1000 + event->input_event_usec / 1000;
    if (event->value == 1 && button->down < 0) button->down = t;
    if (event->value != 0) return false;
    bool tap = button->down >= 0 && t >= button->down && t - button->down < 2000;
    button->down = -1;
    return tap;
}

static int read_button(int fd, struct button *button)
{
    struct input_event events[16];
    ssize_t size = read(fd, events, sizeof(events));
    if (size < 0 && (errno == EINTR || errno == EAGAIN)) return 0;
    if (size <= 0 || size % sizeof(events[0])) return -1;
    bool tap = false;
    for (size_t i = 0; i < (size_t)size / sizeof(events[0]); i++)
        if (short_press(button, &events[i])) tap = true;
    return tap;
}

struct sample { int fd; pid_t pid; int64_t deadline; };

static void start_sample(struct sample *s, int64_t now)
{
    int pipefd[2];
    if (pipe2(pipefd, O_CLOEXEC) < 0) return;
    pid_t pid = fork();
    if (pid == 0) {
        if (dup2(pipefd[1], STDOUT_FILENO) < 0) _exit(1);
        execl("/usr/libexec/m7350-display-status", "m7350-display-status", (char *)NULL);
        _exit(1);
    }
    close(pipefd[1]);
    if (pid < 0) { close(pipefd[0]); return; }
    s->fd = pipefd[0];
    s->pid = pid;
    s->deadline = now + SAMPLE_TIMEOUT_MS;
}

static bool close_sample(struct sample *s, bool cancel)
{
    if (s->fd < 0) return false;
    if (cancel) kill(s->pid, SIGKILL);
    close(s->fd);
    s->fd = -1;
    int status;
    pid_t result;
    do { result = waitpid(s->pid, &status, 0); } while (result < 0 && errno == EINTR);
    return result > 0 && WIFEXITED(status) && WEXITSTATUS(status) == 0;
}

static bool parse_sample(char *buf, struct screen_status *s)
{
    for (size_t i = 0; i < STATUS_ROWS; i++) {
        char *end = strchr(buf, '\n');
        if (!end || end == buf || end - buf >= ROW_SIZE) return false;
        *end = 0;
        strcpy(s->row[i], buf);
        buf = end + 1;
    }
    // The original six-line sampler has no bar reading.
    s->signal_bars = 0;
    if (!*buf) return true;
    if (buf[0] < '0' || buf[0] > '4' || buf[1] != '\n' || buf[2]) return false;
    s->signal_bars = (unsigned)(buf[0] - '0');
    return true;
}

static int show_sample(int fb, struct sample *s, bool timed_out)
{
    // The bounded status lines fit in a single pipe buffer. POLLHUP means the
    // writer closed stdout, so this read never holds up the power button.
    char buf[STATUS_ROWS * ROW_SIZE + sizeof("4\n")];
    ssize_t n = -1;
    if (!timed_out) {
        do { n = read(s->fd, buf, sizeof(buf)); } while (n < 0 && errno == EINTR);
    }
    struct screen_status current = unknown;
    if (close_sample(s, timed_out) && n > 0 && (size_t)n < sizeof(buf)) {
        buf[n] = 0;
        if (!parse_sample(buf, &current)) current = unknown;
    }
    draw_status(frame, &current);
    return present(fb);
}

static int run(int fb)
{
    int key = -1;
    struct button button = { .down = -1 };
    struct sample sample = { .fd = -1 };
    enum page page = PATTERN;
    int rc = -1;
    if (wake_panel(fb, page) < 0) goto done;
    int64_t now = now_ms(), pattern_end = now + PATTERN_MS, idle = now + IDLE_MS;
    int64_t scan = now, refresh = now;
    while (!stopping) {
        now = now_ms();
        if (key < 0 && now >= scan) {
            key = open_power_key();
            scan = now + REFRESH_MS;
            if (key >= 0) idle = now + IDLE_MS;
        }
        if (page == PATTERN && now >= pattern_end) {
            page = STATUS;
            draw_status(frame, &unknown);
            if (present(fb) < 0) goto done;
        }
        // Keep the status visible if the wake key has not appeared.
        if (page != ASLEEP && key >= 0 && now >= idle) {
            close_sample(&sample, true);
            if (sleep_panel(fb) < 0) goto done;
            page = ASLEEP;
        }
        if (page == STATUS) {
            if (sample.fd >= 0 && now >= sample.deadline && show_sample(fb, &sample, true) < 0) goto done;
            if (sample.fd < 0 && now >= refresh) {
                start_sample(&sample, now);
                refresh = now + REFRESH_MS;
            }
        }
        int64_t next = key < 0 ? scan : idle;
        if (page == PATTERN && pattern_end < next) next = pattern_end;
        if (page == STATUS && refresh < next) next = refresh;
        if (sample.fd >= 0 && sample.deadline < next) next = sample.deadline;
        int64_t delay = next - now_ms();
        int timeout = page == ASLEEP ? -1 : delay > 0 ? (int)delay : 0;
        struct pollfd fds[] = {{ .fd = key, .events = POLLIN }, { .fd = sample.fd }};
        if (poll(fds, 2, timeout) < 0) {
            if (errno == EINTR) continue;
            goto done;
        }
        if (fds[1].revents && show_sample(fb, &sample, false) < 0) goto done;
        if (!fds[0].revents) continue;
        int tap = (fds[0].revents & (POLLERR | POLLHUP | POLLNVAL)) ? -1 : read_button(key, &button);
        if (tap < 0) {
            close(key);
            key = -1;
            button = (struct button){ .down = -1 };
            scan = now_ms();
        }
        // Losing the only wake key also restores the visible status page.
        if (tap != 0) {
            idle = now_ms() + IDLE_MS;
            if (page == ASLEEP) {
                page = STATUS;
                if (wake_panel(fb, page) < 0) goto done;
                refresh = now_ms();
            }
        }
    }
    rc = 0;
done:
    if (rc < 0) perror("M7350 display");
    close_sample(&sample, true);
    if (key >= 0) close(key);
    if (page != ASLEEP) sleep_panel(fb);
    return rc;
}

static void stop(int signum)
{
    (void)signum;
    stopping = 1;
}

int main(void)
{
    struct sigaction action = { .sa_handler = stop };
    sigemptyset(&action.sa_mask);
    sigaction(SIGTERM, &action, NULL);
    sigaction(SIGINT, &action, NULL);
    int fb = open_panel();
    if (fb < 0) { perror("M7350 /dev/fb0"); return 1; }
    int result = run(fb);
    close(fb);
    return result < 0;
}
