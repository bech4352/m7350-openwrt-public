// SPDX-License-Identifier: GPL-2.0-only
#define main wds_probe_main
#include "../../device/lte/m7350-wds-status.c"
#undef main
#include <assert.h>

int main(void)
{
    uint8_t response[] = {2, 1, 0, 0x22, 0, 11, 0,
                          2, 4, 0, 0, 0, 0, 0, 1, 1, 0, 2};
    assert(report_status(response, sizeof(response), PACKET_STATUS) == 0);
    for (size_t size = 0; size < sizeof(response); size++)
        assert(report_status(response, size, PACKET_STATUS) < 0);
    response[10] = 1;
    assert(report_status(response, sizeof(response), PACKET_STATUS) < 0);
    response[10] = 0;
    response[14] = 9;
    assert(report_status(response, sizeof(response), PACKET_STATUS) < 0);
    uint8_t serving[] = {2, 1, 0, 0x24, 0, 16, 0,
                         2, 4, 0, 0, 0, 0, 0, 1, 6, 0, 1, 0, 1, 2, 1, 8};
    assert(report_status(serving, sizeof(serving), SERVING_SYSTEM) == 0);
    assert(report_status(serving, sizeof(serving), PACKET_STATUS) < 0);
    serving[21] = 8;
    assert(report_status(serving, sizeof(serving), SERVING_SYSTEM) < 0);
    uint8_t card[29] = {[8] = 1, [9] = 1, [14] = 1, [15] = 2, [16] = 7};
    assert(report_card(card, sizeof(card)) == 0);
    card[21] = 1;
    assert(report_card(card, sizeof(card)) < 0);
    uint8_t signal[] = {2,1,0,0x4f,0,7,0,2,4,0,0,0,0,0};
    assert(report_status(signal, sizeof(signal), SIGNAL_INFO) == 0);
    uint8_t lte[] = {2,1,0,0x4f,0,16,0,2,4,0,0,0,0,0,0x14,6,0,0xbf,0xf6,0x9c,0xff,0,0};
    assert(report_status(lte, sizeof(lte), SIGNAL_INFO) == 0);
    uint8_t mode[] = {2,1,0,0x2d,0,11,0,2,4,0,0,0,0,0,1,1,0,1};
    assert(report_status(mode, sizeof(mode), OPERATING_MODE) == 1);
    uint8_t request[11];
    const uint8_t online[] = {0, 1, 0, 0x2e, 0, 4, 0, 1, 1, 0, 0};
    assert(build_request(request, SET_OPERATING_MODE) == sizeof(online));
    assert(memcmp(request, online, sizeof(online)) == 0);
    assert(build_request(request, OPERATING_MODE) == 7 && request[5] == 0);
    uint8_t ack[] = {2,1,0,0x2e,0,7,0,2,4,0,0,0,0,0};
    assert(report_status(ack, sizeof(ack), SET_OPERATING_MODE) == 0);
    ack[10] = 1;
    ack[12] = 60;
    assert(report_status(ack, sizeof(ack), SET_OPERATING_MODE) == -2);

    // The web poll gets one JSON field per valid measurement, including signed dBm.
    FILE *capture = tmpfile();
    int console = dup(STDOUT_FILENO);
    fflush(stdout);
    assert(capture && console >= 0 && dup2(fileno(capture), STDOUT_FILENO) >= 0);
    monitor = true;
    serving[21] = 1;
    card[21] = 0;
    assert(report_status(serving, sizeof(serving), SERVING_SYSTEM) == 0);
    assert(report_status(lte, sizeof(lte), SIGNAL_INFO) == 0);
    assert(report_card(card, sizeof(card)) == 0);
    lte[17] = 0x80;
    lte[19] = lte[20] = 0xff;
    assert(report_status(lte, sizeof(lte), SIGNAL_INFO) == 0);
    assert(report_card(card, sizeof(card)-1) < 0);
    fflush(stdout);
    rewind(capture);
    char out[256] = {0};
    assert(fread(out, 1, sizeof(out)-1, capture) > 0);
    assert(strcmp(out, "\"registration\":1,\"attachment\":1,\"rat\":8,\"rssi\":-65,\"rsrp\":-100,\"card\":1,\"sim\":7") == 0);
    assert(dup2(console, STDOUT_FILENO) >= 0);
    close(console);
    fclose(capture);
    return 0;
}
