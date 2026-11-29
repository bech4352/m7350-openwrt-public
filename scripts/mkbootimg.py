#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build a Qualcomm Android boot image (header v0 with dt_size), as LK expects.

Layout: header page, kernel, ramdisk, second stage, dt (QCDT table or none),
each padded to the page size. The id field holds the SHA-1 that AOSP/CAF
mkbootimg computes; LK does not check it on this device.

Usage:
  mkbootimg.py --kernel zImage [--ramdisk rd.cpio.gz] [--dt dt.img]
               [--cmdline "..."] [--kernel-addr 0x80008000]
               [--ramdisk-addr 0x82000000] [--tags-addr 0x81e00000]
               [--second-addr 0x80f00000] [--pagesize 2048] -o boot.img
"""
import argparse
import hashlib
import struct
import sys

BOOT_MAGIC = b"ANDROID!"


def pad(data, page):
    return data + b"\x00" * ((page - len(data) % page) % page)


def build(kernel, ramdisk=b"", dt=b"", second=b"", cmdline="", name="",
          kernel_addr=0x80008000, ramdisk_addr=0x82000000, second_addr=0x80f00000,
          tags_addr=0x81e00000, page_size=2048):
    if len(cmdline) >= 512:
        raise ValueError("cmdline longer than 511 bytes")
    sha = hashlib.sha1()
    for blob in (kernel, ramdisk, second):
        sha.update(blob)
        sha.update(struct.pack("<I", len(blob)))
    if dt:
        sha.update(dt)
        sha.update(struct.pack("<I", len(dt)))
    header = BOOT_MAGIC + struct.pack(
        "<10I", len(kernel), kernel_addr, len(ramdisk), ramdisk_addr,
        len(second), second_addr, tags_addr, page_size, len(dt), 0)
    header += name.encode()[:15].ljust(16, b"\x00")
    header += cmdline.encode().ljust(512, b"\x00")
    header += sha.digest().ljust(32, b"\x00")
    header += b"\x00" * 1024  # extra_cmdline
    out = pad(header, page_size) + pad(kernel, page_size)
    if ramdisk:
        out += pad(ramdisk, page_size)
    if second:
        out += pad(second, page_size)
    if dt:
        out += pad(dt, page_size)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--kernel", required=True)
    ap.add_argument("--ramdisk")
    ap.add_argument("--dt")
    ap.add_argument("--cmdline", default="")
    ap.add_argument("--kernel-addr", type=lambda s: int(s, 0), default=0x80008000)
    ap.add_argument("--ramdisk-addr", type=lambda s: int(s, 0), default=0x82000000)
    ap.add_argument("--second-addr", type=lambda s: int(s, 0), default=0x80f00000)
    ap.add_argument("--tags-addr", type=lambda s: int(s, 0), default=0x81e00000)
    ap.add_argument("--pagesize", type=int, default=2048)
    ap.add_argument("-o", "--output", required=True)
    a = ap.parse_args()
    read = lambda p: open(p, "rb").read() if p else b""
    img = build(read(a.kernel), read(a.ramdisk), read(a.dt), cmdline=a.cmdline,
                kernel_addr=a.kernel_addr, ramdisk_addr=a.ramdisk_addr,
                second_addr=a.second_addr, tags_addr=a.tags_addr, page_size=a.pagesize)
    open(a.output, "wb").write(img)
    print(f"{a.output}: {len(img)} bytes")


if __name__ == "__main__":
    sys.exit(main())
