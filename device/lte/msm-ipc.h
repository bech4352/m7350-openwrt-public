// SPDX-License-Identifier: GPL-2.0-only
#ifndef M7350_MSM_IPC_H
#define M7350_MSM_IPC_H
#include <stdint.h>

// Layout from include/uapi/linux/msm_ipc.h in Qualcomm's downstream kernel.
enum { MSM_IPC = 27, ADDR_ID = 2, WDS = 1, DMS = 2, NAS = 3, UIM = 11 };
struct ipc_address {
    uint16_t family;
    uint8_t pad[2], type, align[3];
    uint32_t node, port;
    uint8_t reserved[4];
};
struct service { uint32_t node, port, service, instance; };
struct lookup {
    uint32_t service, instance;
    int32_t capacity, found;
    uint32_t mask;
    struct service result[16];
};
_Static_assert(sizeof(struct ipc_address) == 20, "IPC router address ABI");

static unsigned le16(const uint8_t *p)
{
    return p[0] | (p[1] << 8);
}

#endif
