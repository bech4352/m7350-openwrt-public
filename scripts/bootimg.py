#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Unpack a Qualcomm Android boot image (header v0 with a QCDT device-tree blob).

Writes kernel (zImage), ramdisk, second stage and dt.img into OUTDIR, splits
dt.img into one .dtb per unique blob, and prints the QCDT table so you can see
which DTB the bootloader picks for which SoC / board ID.

Usage: bootimg.py boot.img OUTDIR
No third-party dependencies.
"""
import os
import re
import struct
import sys
import zlib

BOOT_MAGIC = b"ANDROID!"
QCDT_MAGIC = b"QCDT"


def pad(n, page):
    return (n + page - 1) // page * page


def parse_boot(data):
    if data[:8] != BOOT_MAGIC:
        sys.exit("not an Android boot image (missing ANDROID! magic)")
    (kernel_size, kernel_addr, ramdisk_size, ramdisk_addr, second_size,
     second_addr, tags_addr, page_size, dt_size) = struct.unpack_from("<9I", data, 8)
    name = data[48:64].split(b"\0", 1)[0].decode(errors="replace")
    cmdline = data[64:576].split(b"\0", 1)[0].decode(errors="replace")
    hdr = dict(kernel_size=kernel_size, kernel_addr=kernel_addr,
               ramdisk_size=ramdisk_size, ramdisk_addr=ramdisk_addr,
               second_size=second_size, second_addr=second_addr,
               tags_addr=tags_addr, page_size=page_size, dt_size=dt_size,
               name=name, cmdline=cmdline)
    off = page_size
    parts = {}
    for key, size in (("kernel", kernel_size), ("ramdisk", ramdisk_size),
                      ("second", second_size), ("dt.img", dt_size)):
        parts[key] = data[off:off + size]
        off += pad(size, page_size)
    return hdr, parts


def parse_qcdt(dt):
    """Return list of entries: dict(platform, variant, subtype, soc_rev, pmic, offset, size)."""
    if dt[:4] != QCDT_MAGIC:
        return None
    version, count = struct.unpack_from("<2I", dt, 4)
    fmt = {1: "<5I", 2: "<6I", 3: "<10I"}.get(version)
    if fmt is None:
        sys.exit(f"unsupported QCDT version {version}")
    size = struct.calcsize(fmt)
    entries = []
    for i in range(count):
        v = struct.unpack_from(fmt, dt, 12 + i * size)
        if version == 1:
            e = dict(platform=v[0], variant=v[1], subtype=0, soc_rev=v[2], pmic=(), offset=v[3], size=v[4])
        elif version == 2:
            e = dict(platform=v[0], variant=v[1], subtype=v[2], soc_rev=v[3], pmic=(), offset=v[4], size=v[5])
        else:
            e = dict(platform=v[0], variant=v[1], subtype=v[2], soc_rev=v[3], pmic=v[4:8], offset=v[8], size=v[9])
        entries.append(e)
    return version, entries


def gzip_payloads(zimage):
    for m in re.finditer(b"\x1f\x8b\x08", zimage):
        try:
            # zlib stops at the end of the gzip stream embedded in the zImage.
            yield zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(zimage[m.start():])
        except zlib.error:
            continue


def kernel_version(zimage):
    """Find the gzip payload inside a zImage and return the 'Linux version' banner."""
    for d in gzip_payloads(zimage):
        v = re.search(rb"Linux version [^\n\0]+", d)
        if v:
            return v.group(0).decode(errors="replace")
    return None


def kernel_config(zimage):
    """Read the config embedded in the actual vendor kernel."""
    for payload in gzip_payloads(zimage):
        start = payload.find(b"IKCFG_ST\x1f\x8b\x08")
        if start >= 0:
            return zlib.decompress(payload[start + 8:], 16 + zlib.MAX_WBITS).splitlines()
    return []


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    data = open(src, "rb").read()
    hdr, parts = parse_boot(data)

    print(f"page size     : {hdr['page_size']}")
    print(f"kernel        : {hdr['kernel_size']} bytes @ 0x{hdr['kernel_addr']:08x}")
    print(f"ramdisk       : {hdr['ramdisk_size']} bytes")
    print(f"dt.img        : {hdr['dt_size']} bytes")
    print(f"cmdline       : {hdr['cmdline']}")
    for key, blob in parts.items():
        if blob:
            open(os.path.join(out, key), "wb").write(blob)

    kv = kernel_version(parts["kernel"])
    print(f"kernel banner : {kv or 'not found (kernel not gzip-compressed?)'}")

    qc = parse_qcdt(parts["dt.img"]) if parts["dt.img"] else None
    if not qc:
        print("no QCDT table found")
        return
    version, entries = qc
    print(f"\nQCDT v{version}, {len(entries)} entries")
    print(f"{'msm-id':>6} {'board':>5} {'sub':>3} {'soc_rev':>8}  dtb")
    written = {}
    for e in entries:
        name = f"dtb_{e['offset']:08x}.dtb"
        if e["offset"] not in written:
            blob = parts["dt.img"][e["offset"]:e["offset"] + e["size"]]
            # the stored size is page-aligned; trim to the FDT's own totalsize
            if blob[:4] == b"\xd0\x0d\xfe\xed":
                blob = blob[:struct.unpack_from(">I", blob, 4)[0]]
            open(os.path.join(out, name), "wb").write(blob)
            written[e["offset"]] = name
        print(f"{e['platform']:>6} {e['variant']:>5} {e['subtype']:>3} 0x{e['soc_rev']:06x}  {name}")


if __name__ == "__main__":
    main()
