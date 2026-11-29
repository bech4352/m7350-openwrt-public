// SPDX-License-Identifier: GPL-2.0-only
// Query WDS and NAS over Qualcomm's downstream MSM IPC Router (Linux 3.18).
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

#include "msm-ipc.h"

// QMI service header followed by little-endian type/length/value fields.
enum { PACKET_STATUS = 0x22, SERVING_SYSTEM = 0x24, OPERATING_MODE = 0x2d, SET_OPERATING_MODE = 0x2e,
       CARD_STATUS = 0x2f, SIGNAL_INFO = 0x4f };

// The LuCI poll only reads NAS/UIM. Missing measurements stay absent from JSON.
static bool monitor, have_field;
static void field(const char *name, int value)
{
    printf("%s\"%s\":%d", have_field ? "," : "", name, value);
    have_field = true;
}

static int report_card(const uint8_t *value, size_t len)
{
    // Four primary/secondary provisioning indexes precede the card array.
    if (len < 9)
        return -1;
    if (!value[8]) {
        if (!monitor) puts("SIM: no slots reported");
        return 0;
    }
    if (len < 15)
        return -1;
    // The M7350 has one physical slot. Report its applications, omitting AIDs.
    const char *cards[] = {"absent", "present", "error"};
    const char *apps[] = {"unknown", "detected", "PIN required", "PUK required",
                          "personalization check", "blocked", "illegal", "ready"};
    if (!monitor) printf("SIM slot 1: %s (%u), card error code %u\n",
           value[9] < 3 ? cards[value[9]] : "unknown", value[9], value[13]);
    size_t pos = 15;
    int selected = 0, app_state = -1;
    for (unsigned i = 0; i < value[14]; i++) {
        if (len - pos < 14)
            return -1;
        size_t record = 14U + value[pos + 6];
        if (len - pos < record)
            return -1;
        unsigned state = value[pos + 1];
        if ((value[pos] == 1 || value[pos] == 2) && value[pos] > selected) {
            selected = value[pos];
            app_state = state;
        }
        if (!monitor) printf("SIM app type %u: %s (%u)\n", value[pos],
               state < 8 ? apps[state] : "unknown", state);
        pos += record;
    }
    if (monitor) {
        field("card", value[9]);
        if (value[9] == 1 && app_state >= 0) field("sim", app_state);
    }
    return 0;
}

static int report_status(const uint8_t *p, size_t size, unsigned message)
{
    if (size < 7 || p[0] != 2 || le16(p + 1) != 1 ||
        le16(p + 3) != message || le16(p + 5) != size - 7)
        return -1;

    const uint8_t *value = NULL;
    unsigned value_len = 0;
    unsigned value_type = 1;
    if (message == SIGNAL_INFO)
        value_type = 0x14;
    if (message == CARD_STATUS)
        value_type = 0x10;
    int result = -1;
    for (size_t i = 7; i < size;) {
        if (size - i < 3)
            return -1;
        unsigned type = p[i], len = le16(p + i + 1);
        i += 3;
        if (len > size - i)
            return -1;
        if (type == 2 && len == 4) {
            result = le16(p + i);
            if (result)
                fprintf(stderr, "QMI message %#04x: error %u\n", message, le16(p + i + 2));
        }
        if (type == value_type) {
            value = p + i;
            value_len = len;
        }
        i += len;
    }
    if (result > 0)
        return -2;  // Valid modem reply with a QMI error code
    if (result < 0)
        return -1;
    if (message == SET_OPERATING_MODE) {
        puts("modem acknowledged online-mode request");
        return 0;
    }
    if (message == SIGNAL_INFO) {
        if (!value) {
            if (!monitor) puts("LTE measurement: unavailable");
            return 0;
        }
        if (value_len < 6)
            return -1;
        int rssi = (int8_t)value[0], rsrp = (int16_t)le16(value + 2);
        if (monitor) {
            if (rssi >= -125 && rssi < 0) field("rssi", rssi);
            if (rsrp >= -140 && rsrp <= -44) field("rsrp", rsrp);
        } else {
            printf("LTE measured RSSI %d dBm, RSRP %d dBm\n", rssi, rsrp);
        }
        return 0;
    }
    if (!value || !value_len)
        return -1;
    if (message == CARD_STATUS)
        return report_card(value, value_len);
    if (message == OPERATING_MODE) {
        const char *modes[] = {"online", "low power", "factory test", "offline",
                               "reset", "shutting down", "persistent low power", "mode-only low power"};
        printf("operating mode: %s (%u)\n", value[0] < 8 ? modes[value[0]] : "unknown", value[0]);
        return value[0];
    }
    if (message == SERVING_SYSTEM) {
        if (value_len < 5 || value_len < 5U + value[4])
            return -1;
        if (monitor) {
            field("registration", value[0]);
            field("attachment", value[2]);
            if (value[4])
                field("rat", memchr(value + 5, 8, value[4]) ? 8 : value[5]);
            return 0;
        }
        const char *registration[] = {"not registered", "registered", "searching", "denied", "unknown"};
        const char *attachment[] = {"unknown", "attached", "detached"};
        printf("registration: %s (%u)\n", value[0] < 5 ? registration[value[0]] : "unknown", value[0]);
        printf("packet domain: %s (%u)\n", value[2] < 3 ? attachment[value[2]] : "unknown", value[2]);
        for (unsigned i = 0; i < value[4]; i++) {
            unsigned radio = value[5 + i];
            printf("radio: %u%s\n", radio, radio == 8 ? " (LTE)" : "");
        }
        return 0;
    }
    int status = value[0];
    const char *names[] = {"unknown", "disconnected", "connected",
                           "suspended", "authenticating"};
    printf("packet service: %s (%d)\n", status < 5 ? names[status] : "unknown", status);
    return 0;
}

// DMS Set Operating Mode contains one 1-byte mode TLV, with 0 meaning online.
// All other supported messages are read-only queries with an empty TLV list.
static size_t build_request(uint8_t out[11], uint8_t message)
{
    const uint8_t header[] = {0, 1, 0, message, 0, 0, 0};
    memcpy(out, header, sizeof(header));
    if (message != SET_OPERATING_MODE)
        return sizeof(header);
    out[5] = 4;
    const uint8_t online[] = {1, 1, 0, 0};
    memcpy(out + sizeof(header), online, sizeof(online));
    return sizeof(header) + sizeof(online);
}

static int query(int fd, const struct service *service, uint8_t message)
{
    struct ipc_address peer = {.family = MSM_IPC, .type = ADDR_ID,
                               .node = service->node, .port = service->port};
    uint8_t request[11];
    size_t size = build_request(request, message);
    if (sendto(fd, request, size, 0, (void *)&peer, sizeof(peer)) < 0) {
        perror("send QMI request");
        return -1;
    }
    struct ipc_address from = {0};
    socklen_t addrlen = sizeof(from);
    uint8_t reply[4096];
    ssize_t n = recvfrom(fd, reply, sizeof(reply), 0, (void *)&from, &addrlen);
    if (n < 0) {
        perror("receive QMI response");
        return -1;
    }
    if (addrlen < 16 || from.type != ADDR_ID || from.node != peer.node ||
        from.port != peer.port) {
        fprintf(stderr, "No valid status response from the selected QMI endpoint\n");
        return -1;
    }
    int result = report_status(reply, (size_t)n, message);
    if (result == -1)
        fprintf(stderr, "Malformed QMI reply for message %#04x\n", message);
    return result;
}

static int try_online(int fd, const struct service *service)
{
    int mode = query(fd, service, OPERATING_MODE);
    if (mode == 5) {
        puts("Waiting 10 s to recheck the shutdown indication");
        sleep(10);
        mode = query(fd, service, OPERATING_MODE);
    }
    if (mode <= 0)
        return mode;  // Already online or unable to read the mode
    if (mode != 1 && mode != 3 && mode != 5) {
        fprintf(stderr, "Skipping online request in operating mode %d\n", mode);
        return -1;
    }
    puts("Requesting DMS operating mode online once");
    return query(fd, service, SET_OPERATING_MODE);
}

static int run_query(unsigned id, const char *name, uint8_t message)
{
    int fd = socket(MSM_IPC, SOCK_DGRAM, 0);
    if (fd < 0) {
        perror("open MSM IPC router");
        return 1;
    }
    struct timeval timeout = {.tv_sec = monitor ? 1 : 3};
    if (setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) ||
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout))) {
        perror("set socket timeout");
        close(fd);
        return 1;
    }
    struct lookup lookup = {.service = id, .capacity = 16};
    if (ioctl(fd, _IOWR(0xc3, 2, struct ipc_address), &lookup) < 0) {
        perror("look up QMI service");
        close(fd);
        return 1;
    }
    if (!lookup.found) {
        fprintf(stderr, "MSM IPC router available, no %s endpoint registered\n", name);
        close(fd);
        return 1;
    }
    if (message == SET_OPERATING_MODE && lookup.found != 1) {
        fprintf(stderr, "Ambiguous DMS endpoint; skipping online request\n");
        close(fd);
        return 1;
    }
    int answered = 0;
    for (int i = 0; i < lookup.found && i < lookup.capacity; i++) {
        const struct service *service = &lookup.result[i];
        if (monitor && (service->service != id || service->node != 3 || service->instance != 1))
            continue;
        if (!monitor) printf("%s message %#04x instance %#x node %u port %u\n", name, message, service->instance,
               service->node, service->port);
        int result = message == SET_OPERATING_MODE ? try_online(fd, service) :
                                                     query(fd, service, message);
        answered |= result >= 0;
        if (monitor) break;
    }
    close(fd);
    return answered ? 0 : 1;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (argc == 1)
        return run_query(WDS, "WDS", PACKET_STATUS);
    if (argc == 2 && !strcmp(argv[1], "--registration"))
        return run_query(NAS, "NAS", SERVING_SYSTEM);
    if (argc == 2 && !strcmp(argv[1], "--try-online"))
        return run_query(DMS, "DMS", SET_OPERATING_MODE);
    if (argc == 2 && !strcmp(argv[1], "--monitor")) {
        monitor = true;
        putchar('{');
        run_query(NAS, "NAS", SERVING_SYSTEM);
        run_query(NAS, "NAS", SIGNAL_INFO);
        run_query(UIM, "UIM", CARD_STATUS);
        puts("}");
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "--radio-status")) {
        int failed = run_query(DMS, "DMS", OPERATING_MODE);
        failed |= run_query(UIM, "UIM", CARD_STATUS);
        failed |= run_query(NAS, "NAS", SIGNAL_INFO);
        failed |= run_query(NAS, "NAS", SERVING_SYSTEM);
        return failed;
    }
    fprintf(stderr, "usage: %s [--registration|--radio-status|--monitor|--try-online]\n", argv[0]);
    return 2;
}
