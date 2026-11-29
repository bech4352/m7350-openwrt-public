// SPDX-License-Identifier: GPL-2.0-only
#define main data_main
#include "../../device/lte/m7350-data.c"
#undef main
#include <assert.h>

int main(void)
{
    struct request q = {.size = 7};
    dpm_request(&q);
    const uint8_t ports[] = {
        0x10,20,0, 1,10,'D','A','T','A','5','_','C','N','T','L', 4,0,0,0,0,0,0,0,
        0x11,17,0, 1,4,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
    };
    assert(q.size == 7 + sizeof(ports));
    assert(!memcmp(q.data + 7, ports, sizeof(ports)));
    q.size = 7;
    endpoint(&q, 0x10, 6);
    byte(&q, 0x11, MUX);
    const uint8_t bind[] = {0x10,8,0,4,0,0,0,6,0,0,0, 0x11,1,0,1};
    assert(q.size == 7 + sizeof(bind) && !memcmp(q.data + 7, bind, sizeof(bind)));
    q.size = 7;
    start_request(&q, "apn", AUTH_AUTO, "", "");
    const uint8_t plain[] = {0x14,3,0,'a','p','n',0x19,1,0,4};
    assert(q.size == 7 + sizeof(plain) && !memcmp(q.data + 7, plain, sizeof(plain)));
    q.size = 7;
    start_request(&q, "apn", AUTH_AUTO, "u", "p");
    const uint8_t auth[] = {0x14,3,0,'a','p','n',0x16,1,0,3,0x17,1,0,'u',0x18,1,0,'p',0x19,1,0,4};
    assert(q.size == 7 + sizeof(auth) && !memcmp(q.data + 7, auth, sizeof(auth)));
    q.size = 7;
    start_request(&q, "", AUTH_AUTO, "", "");
    const uint8_t modem_default[] = {0x19,1,0,4};
    assert(q.size == 7 + sizeof(modem_default) && !memcmp(q.data + 7, modem_default, sizeof(modem_default)));
    q.size = 7;
    start_request(&q, "", AUTH_NONE, "unused", "unused");
    const uint8_t no_auth[] = {0x16,1,0,0,0x19,1,0,4};
    assert(q.size == 7 + sizeof(no_auth) && !memcmp(q.data + 7, no_auth, sizeof(no_auth)));
    for (int mode = AUTH_PAP; mode <= AUTH_CHAP; mode++) {
        q.size = 7;
        start_request(&q, "", mode, "u", "p");
        const uint8_t selected[] = {0x16,1,0,mode,0x17,1,0,'u',0x18,1,0,'p',0x19,1,0,4};
        assert(q.size == 7 + sizeof(selected) && !memcmp(q.data + 7, selected, sizeof(selected)));
    }
    assert(auth_preference("") == AUTH_AUTO && auth_preference("auto") == AUTH_AUTO);
    assert(auth_preference("pap") == AUTH_PAP && auth_preference("chap") == AUTH_CHAP);
    assert(auth_preference("none") == AUTH_NONE && auth_preference("bad") == AUTH_INVALID);

    // Registration and PS attachment must both come from the same valid NAS reply.
    uint8_t serving[] = {1, 2, 1, 2, 1, 8};
    struct field system = {serving, sizeof(serving)};
    assert(packet_attached(system));
    serving[0] = 2;  // searching
    assert(!packet_attached(system));
    serving[0] = 1;
    serving[2] = 2;  // registered, but packet service is detached
    assert(!packet_attached(system));
    serving[2] = 1;
    serving[4] = 2;  // truncated radio list
    assert(!packet_attached(system));
    assert(!packet_attached((struct field){0}));

    struct reply r = {.data = {2,1,0,0x2d,0,35,0, 2,4,0,0,0,0,0,
        0x1e,4,0,123,64,1,10, 0x20,4,0,1,64,1,10, 0x21,4,0,252,255,255,255,
        0x15,4,0,8,8,8,8}};
    struct ipv4 ip;
    assert(parse_reply(&r, 42) == 0 && settings(&r, &ip) == 0);
    assert(!strcmp(ip.address,"10.1.64.123") && !strcmp(ip.prefix,"30"));
    assert(!strcmp(ip.gateway,"10.1.64.1") && !strcmp(ip.dns1,"8.8.8.8") && !*ip.dns2);
    r.data[31] = 250;
    assert(settings(&r,&ip) < 0);
    r.field[0x21] = (struct field){0};
    assert(settings(&r,&ip) == 0 && !strcmp(ip.prefix,"32"));
    r.field[0x1e] = (struct field){0};
    assert(settings(&r,&ip) < 0);
    for (size_t i = 0; i < 42; i++) assert(parse_reply(&r, i) < 0);
    r.data[35] = 0x1e;
    assert(parse_reply(&r,42) < 0); // duplicate IPv4 address
    r.data[35] = 0x15; r.data[36] = 5;
    assert(parse_reply(&r,42) < 0); // TLV runs off the end
    r.data[36] = 4; r.data[10] = 1; r.data[12] = 14;
    assert(parse_reply(&r,42) == 14);
    puts("DPM, mux bind, APN/authentication and WDS IPv4 settings: ok");
    return 0;
}
