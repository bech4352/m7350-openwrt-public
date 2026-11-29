// SPDX-License-Identifier: GPL-2.0-only
// One netifd-owned IPv4 call over the M7350 v5 downstream IPC router.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <net/if.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "msm-ipc.h"

enum { WDA = 0x1a, DPM = 0x2f, EMBEDDED = 4, MUX = 1, QMAP = 5 };
enum { START = 0x20, STOP = 0x21, STATUS = 0x22, SETTINGS = 0x2d, BIND_MUX = 0xa2 };
enum { NAS_SERVING_SYSTEM = 0x24 };
#define HOOK "/lib/netifd/m7350-data-link"
static volatile sig_atomic_t stopping;
static void on_stop(int sig) { (void)sig; stopping = 1; }

static char call_error[160];

// Keep the most recent failed attempt across netifd retries in this RAM boot.
static void save_call_error(void)
{
    char path[] = "/var/run/m7350-last-call-error.XXXXXX";
    int fd = mkstemp(path);
    if (fd < 0) return;
    size_t len = strlen(call_error);
    ssize_t n = write(fd, call_error, len);
    if (close(fd) || n != (ssize_t)len || rename(path, "/var/run/m7350-last-call-error"))
        unlink(path);
}

static uint32_t le32(const uint8_t *p)
{
    return le16(p) | ((uint32_t)le16(p + 2) << 16);
}

static void put16(uint8_t *p, unsigned v) { p[0] = v; p[1] = v >> 8; }
static void put32(uint8_t *p, uint32_t v) { put16(p, v); put16(p + 2, v >> 16); }

struct request { uint8_t data[512]; size_t size; };
struct field { const uint8_t *p; size_t n; };
struct reply { uint8_t data[4096]; struct field field[256]; };
struct client { int fd; uint16_t txn; struct ipc_address peer; unsigned service; };

static int open_client(struct client *c, unsigned service)
{
    c->service = service;
    c->fd = socket(MSM_IPC, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (c->fd < 0) { perror("MSM IPC socket"); return -1; }
    struct timeval tv = {.tv_sec = 3};
    if (setsockopt(c->fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv))) {
        perror("MSM IPC send timeout"); return -1;
    }
    struct lookup l = {.service = service, .capacity = 16};
    if (ioctl(c->fd, _IOWR(0xc3, 2, struct ipc_address), &l) < 0) {
        perror("QMI service lookup"); return -1;
    }
    int matches = 0;
    for (int i = 0; i < l.found && i < l.capacity; ++i) {
        const struct service *s = &l.result[i];
        if (s->node != 3 || s->instance != 1 || s->service != service) continue;
        c->peer = (struct ipc_address){.family = MSM_IPC, .type = ADDR_ID,
                                       .node = s->node, .port = s->port};
        ++matches;
    }
    if (matches != 1 || l.found > l.capacity) {
        fprintf(stderr, "QMI service %#x: expected one modem endpoint on node 3, instance 1 (found %d)\n", service, matches);
        return -1;
    }
    return 0;
}

static void tlv(struct request *q, unsigned type, const void *p, size_t n)
{
    // Caller bounds each variable-length field before constructing a request.
    if (n + 3 > sizeof(q->data) - q->size) abort();
    uint8_t *dst = q->data + q->size;
    dst[0] = type;
    put16(dst + 1, n);
    memcpy(dst + 3, p, n);
    q->size += n + 3;
}

static void word(struct request *q, unsigned type, uint32_t v)
{
    uint8_t b[4]; put32(b, v); tlv(q, type, b, sizeof(b));
}

static void byte(struct request *q, unsigned type, uint8_t v) { tlv(q, type, &v, 1); }

static void endpoint(struct request *q, unsigned type, uint32_t id)
{
    uint8_t b[8]; put32(b, EMBEDDED); put32(b + 4, id); tlv(q, type, b, sizeof(b));
}

static int parse_reply(struct reply *r, size_t n)
{
    if (n < 7 || le16(r->data + 5) != n - 7) return -1;
    memset(r->field, 0, sizeof(r->field));
    for (size_t pos = 7; pos < n; ) {
        if (n - pos < 3) return -1;
        struct field *f = &r->field[r->data[pos]];
        size_t len = le16(r->data + pos + 1);
        pos += 3;
        if (f->p || len > n - pos) return -1;
        *f = (struct field){r->data + pos, len};
        pos += len;
    }
    struct field result = r->field[2];
    if (result.n != 4) return -1;
    if (!le16(result.p)) return 0;
    unsigned error = le16(result.p + 2);
    return error ? (int)error : -1;
}

static int64_t now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static int call(struct client *c, unsigned msg, struct request *q, struct reply *r, int seconds)
{
    if (++c->txn == 0) ++c->txn;
    put16(q->data + 1, c->txn);
    put16(q->data + 3, msg);
    put16(q->data + 5, q->size - 7);
    if (sendto(c->fd, q->data, q->size, 0, (void *)&c->peer, sizeof(c->peer)) != (ssize_t)q->size) {
        perror("QMI send"); return -1;
    }
    int64_t deadline = now_ms() + seconds * 1000;
    struct pollfd p = {.fd = c->fd, .events = POLLIN};
    while (!stopping || msg == STOP) {
        int left = (int)(deadline - now_ms());
        if (left <= 0) break;
        int ready = poll(&p, 1, left);
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0) break;
        struct ipc_address from = {0};
        socklen_t addrlen = sizeof(from);
        ssize_t n = recvfrom(c->fd, r->data, sizeof(r->data), MSG_DONTWAIT, (void *)&from, &addrlen);
        if (n < 0 && (errno == EAGAIN || errno == EINTR)) continue;
        if (n < 0) { perror("QMI receive"); return -1; }
        if (addrlen < 16 || from.type != ADDR_ID || from.node != c->peer.node ||
            from.port != c->peer.port || n < 7 || r->data[0] != 2 ||
            le16(r->data + 1) != c->txn || le16(r->data + 3) != msg) continue;
        int result = parse_reply(r, n);
        if (result) {
            fprintf(stderr, "service %#x message %#x result %d\n", c->service, msg, result);
            if (c->service == WDS && msg != STOP)
                snprintf(call_error, sizeof(call_error), "WDS message 0x%02x: result %d", msg, result);
            if (result > 0 && c->service == WDS && msg == START && r->field[0x11].n == 4) {
                unsigned type = le16(r->field[0x11].p);
                int reason = (int16_t)le16(r->field[0x11].p + 2);
                snprintf(call_error, sizeof(call_error), "Start Network: WDS %d, call end type %u, reason %d%s",
                         result, type, reason, type == 3 && reason == 2001 ? " (no service)" : "");
                fprintf(stderr, "call end type %u reason %d\n", type, reason);
            }
        }
        return result;
    }
    fprintf(stderr, "service %#x message %#x: %s\n", c->service, msg, stopping ? "interrupted" : "timeout");
    return -1;
}

static bool packet_attached(struct field serving)
{
    // NAS Serving System: registration, CS attach, PS attach, network, RAT list.
    return serving.n >= 5 && serving.n >= 5U + serving.p[4] &&
           serving.p[0] == 1 && serving.p[2] == 1;
}

static bool wait_for_attach(struct reply *r)
{
    fprintf(stderr, "Waiting for mobile network registration and packet attachment\n");
    while (!stopping) {
        // Also pace netifd restarts if WDS reports NO_SERVICE just after attach.
        sleep(10);
        if (stopping) break;
        struct client nas = {.fd = -1};
        struct request q = {.size = 7};
        bool ready = !open_client(&nas, NAS) && !call(&nas, NAS_SERVING_SYSTEM, &q, r, 3) &&
                     packet_attached(r->field[1]);
        if (nas.fd >= 0) close(nas.fd);
        if (ready) return true;
    }
    return false;
}

static void dpm_request(struct request *q)
{
    // Stock mobile, OpenModemPorts: one control port and one hardware port.
    const uint8_t ctrl[] = {1, 10,'D','A','T','A','5','_','C','N','T','L', EMBEDDED,0,0,0, 0,0,0,0};
    const uint8_t hw[17] = {1, EMBEDDED};  // interface 0, RX pipe 0, TX pipe 0
    tlv(q, 0x10, ctrl, sizeof(ctrl)); tlv(q, 0x11, hw, sizeof(hw));
}

static int get_transport(struct client *dpm, struct reply *r)
{
    if (if_nametoindex("rmnet0")) return 0;
    fprintf(stderr, "Waiting for rmnet0: DPM Open Port DATA5_CNTL\n");
    if (open_client(dpm, DPM)) return -1;
    struct request q = {.size = 7};
    dpm_request(&q);
    int ret = call(dpm, 0x20, &q, r, 15);
    if (ret && ret != 26) return -1; // NO_EFFECT can mean already open
    for (int i = 0; i < 30 && !stopping; ++i) {
        if (if_nametoindex("rmnet0")) return 0;
        sleep(1);
    }
    fprintf(stderr, "DPM replied but kernel did not expose rmnet0; inspect bam_dmux_ch_0.2\n");
    return -1;
}

static int raw_transport(uint32_t *ep)
{
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0) { perror("RMNET socket"); return -1; }
    struct ifreq ifr = {.ifr_name = "rmnet0"};
    // Qualcomm 3.18 include/uapi/linux/msm_rmnet.h.
    struct { uint32_t cmd; uint8_t value[20]; } ext = {.cmd = 4};
    ifr.ifr_data = (void *)&ext;
    int ret = -1;
    if (ioctl(fd, 0x89fd, &ifr) || strcmp((char *)ext.value, "rmnet_bam")) {
        fprintf(stderr, "rmnet0 did not identify as rmnet_bam\n"); goto out;
    }
    ext.cmd = 1; put32(ext.value, 2048);
    if (ioctl(fd, 0x89f2, &ifr) || ioctl(fd, 0x89fd, &ifr) || ioctl(fd, 0x89f8, &ifr)) {
        perror("RMNET raw-IP/MRU/open"); goto out;
    }
    ext.cmd = 3;
    if (ioctl(fd, 0x89fd, &ifr)) { perror("RMNET GET_EPID"); goto out; }
    *ep = le32(ext.value);
    fprintf(stderr, "rmnet0 embedded endpoint %u, mux %d\n", *ep, MUX);
    ret = 0;
out:
    close(fd); return ret;
}

static int format_data(struct client *wda, uint32_t ep, struct reply *r)
{
    struct request q = {.size = 7};
    word(&q, 0x11, 2); word(&q, 0x12, QMAP); word(&q, 0x13, QMAP);
    word(&q, 0x16, 2048); endpoint(&q, 0x17, ep);
    if (open_client(wda, WDA) || call(wda, 0x20, &q, r, 10)) return -1;
    for (unsigned t = 0x11; t <= 0x13; ++t) {
        if (r->field[t].n != 4 || le32(r->field[t].p) != (unsigned)(t == 0x11 ? 2 : QMAP)) {
            fprintf(stderr, "WDA did not confirm raw-IP/QMAP, field %#x\n", t); return -1;
        }
    }
    return 0;
}

static int hook(char *const argv[])
{
    pid_t pid = fork();
    if (!pid) { execv(HOOK, argv); perror(HOOK); _exit(127); }
    if (pid < 0) { perror("fork"); return -1; }
    int status;
    while (waitpid(pid, &status, 0) < 0) if (errno != EINTR) return -1;
    return WIFEXITED(status) && !WEXITSTATUS(status) ? 0 : -1;
}

static const char *env(const char *name) { const char *s = getenv(name); return s ? s : ""; }

enum { AUTH_INVALID = -2, AUTH_AUTO = -1, AUTH_NONE = 0, AUTH_PAP = 1, AUTH_CHAP = 2 };

static int auth_preference(const char *name)
{
    if (!*name || !strcmp(name, "auto")) return AUTH_AUTO;
    if (!strcmp(name, "none")) return AUTH_NONE;
    if (!strcmp(name, "pap")) return AUTH_PAP;
    if (!strcmp(name, "chap")) return AUTH_CHAP;
    return AUTH_INVALID;
}

static void start_request(struct request *q, const char *apn, int auth, const char *user, const char *pass)
{
    if (*apn) tlv(q, 0x14, apn, strlen(apn));  // An omitted APN selects the modem default.
    bool credentials = *user || *pass;
    if (auth == AUTH_AUTO && credentials) auth = AUTH_PAP | AUTH_CHAP;
    if (auth != AUTH_AUTO) byte(q, 0x16, auth);
    if (auth > AUTH_NONE && credentials) {
        tlv(q, 0x17, user, strlen(user)); tlv(q, 0x18, pass, strlen(pass));
    }
    byte(q, 0x19, 4);
}

static int start_call(struct client *wds, uint32_t ep, struct reply *r, uint32_t *handle, int auth)
{
    if (open_client(wds, WDS)) return -1;
    struct request bind = {.size = 7};
    endpoint(&bind, 0x10, ep); byte(&bind, 0x11, MUX);
    if (call(wds, BIND_MUX, &bind, r, 10)) return -1;
    struct request start = {.size = 7};
    start_request(&start, env("LTE_APN"), auth, env("LTE_USER"), env("LTE_PASS"));
    if (call(wds, START, &start, r, 60)) return -1;
    if (r->field[1].n != 4 || !(*handle = le32(r->field[1].p))) {
        fprintf(stderr, "Start Network returned no packet data handle\n"); return -1;
    }
    return 0;
}

struct ipv4 { char address[16], prefix[4], gateway[16], dns1[16], dns2[16]; };

static int address(struct field f, char out[16], bool required)
{
    out[0] = 0;
    if (!required && (!f.p || (f.n == 4 && !le32(f.p)))) return 0;
    if (f.n != 4 || !le32(f.p)) return -1;
    struct in_addr addr = {.s_addr = htonl(le32(f.p))};
    return inet_ntop(AF_INET, &addr, out, 16) ? 0 : -1;
}

static int settings(const struct reply *r, struct ipv4 *ip)
{
    if (address(r->field[0x1e], ip->address, true) || address(r->field[0x20], ip->gateway, false) ||
        address(r->field[0x15], ip->dns1, false) || address(r->field[0x16], ip->dns2, false)) return -1;
    unsigned prefix = 32; // A raw-IP point-to-point bearer may omit the mask.
    if (r->field[0x21].p) {
        if (r->field[0x21].n != 4) return -1;
        uint32_t host = ~le32(r->field[0x21].p);
        if (host == UINT32_MAX || (host & (host + 1))) return -1;
        while (host) { --prefix; host >>= 1; }
    }
    snprintf(ip->prefix, sizeof(ip->prefix), "%u", prefix);
    return 0;
}

static int run(char *iface, struct client *dpm, struct client *wda, struct client *wds,
               struct reply *r, uint32_t *handle, int auth)
{
    uint32_t ep;
    strcpy(call_error, "Could not prepare the RMNET transport");
    if (get_transport(dpm, r) || raw_transport(&ep) || hook((char *[]){HOOK, "prepare", NULL})) return -1;
    strcpy(call_error, "Could not negotiate the raw-IP data format");
    if (format_data(wda, ep, r)) return -1;
    strcpy(call_error, "Could not open the IPv4 data call");
    if (start_call(wds, ep, r, handle, auth)) return -1;
    strcpy(call_error, "Could not read the carrier IPv4 settings");
    struct request q = {.size = 7};
    word(&q, 0x10, 0x310);  // DNS, IPv4 address, gateway and subnet mask
    if (call(wds, SETTINGS, &q, r, 8)) return -1;
    struct ipv4 ip;
    if (settings(r, &ip)) { fprintf(stderr, "Invalid WDS IPv4 settings\n"); return -1; }
    strcpy(call_error, "Could not apply the carrier IPv4 settings");
    if (stopping || hook((char *[]){HOOK, "up", iface, ip.address, ip.prefix, ip.gateway, ip.dns1, ip.dns2, NULL})) return -1;
    fprintf(stderr, "netifd accepted IPv4 on rmnet_data0\n");
    strcpy(call_error, "Lost contact with the WDS data service");
    while (!stopping) {
        sleep(10);
        if (stopping) break;
        struct request status = {.size = 7};
        if (call(wds, STATUS, &status, r, 5) || r->field[1].n != 1) return -1;
        unsigned state = r->field[1].p[0];
        if (state != 2 && state != 3) {
            fprintf(stderr, "WDS packet service state %u\n", state);
            snprintf(call_error, sizeof(call_error), "WDS packet service %s (state %u)",
                     state == 1 ? "disconnected" : "left connected state", state);
            if (state == 1) *handle = 0;
            return -1;
        }
    }
    return 0;
}

int main(int argc, char **argv)
{
    int auth = auth_preference(env("LTE_AUTH"));
    if (argc != 2 || auth == AUTH_INVALID || strlen(env("LTE_APN")) > 100 ||
        strlen(env("LTE_USER")) > 127 || strlen(env("LTE_PASS")) > 127) {
        fprintf(stderr, "Invalid netifd interface or carrier profile\n"); return 2;
    }
    struct sigaction sa = {.sa_handler = on_stop};
    sigemptyset(&sa.sa_mask);
    sigaction(SIGTERM, &sa, NULL); sigaction(SIGINT, &sa, NULL);
    struct reply r;
    if (!strcmp(env("LTE_WAIT_FOR_ATTACH"), "1") && !wait_for_attach(&r)) return 0;
    int lock = open("/var/run/m7350-data.lock", O_CREAT | O_RDWR | O_CLOEXEC, 0600);
    if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB)) { perror("M7350 call lock"); return 1; }
    struct client dpm = {.fd = -1}, wda = {.fd = -1}, wds = {.fd = -1};
    uint32_t handle = 0;
    int rc = run(argv[1], &dpm, &wda, &wds, &r, &handle, auth);
    if (rc && !stopping) save_call_error();
    if (handle) {
        struct request q = {.size = 7};
        word(&q, 1, handle);
        if (call(&wds, STOP, &q, &r, 3)) rc = -1;
    }
    if (wds.fd >= 0) close(wds.fd);
    if (wda.fd >= 0) close(wda.fd);
    if (dpm.fd >= 0) close(dpm.fd);
    return rc ? 1 : 0;
}
