#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Validate a Linux initramfs ('newc' cpio, optionally gzip or LZMA-alone) and list entries.

Checks what the kernel's unpacker relies on: the 070701 magic, 4-byte
alignment of headers and data, NUL-terminated names, a TRAILER!!! entry
that ends the archive, and that every entry's parent directory comes
before it. Independent of the writer in build-ramboot.py.

Usage: cpio-check.py ramdisk[.gz] [--list] [--expect PATH ...] [--absent PATH ...]
Exit status 1 if the archive is invalid or an expectation fails.
"""
import argparse
import gzip
import lzma
import stat
import sys


def parse(raw, *, owners=None):
    """Return entries and end offset. If supplied, fill owners with (uid, gid)."""
    pos, ents, order = 0, {}, []
    while True:
        h = raw[pos:pos + 110]
        if len(h) < 110 or h[:6] != b"070701":
            raise ValueError(f"bad header magic at byte {pos}")
        f = [int(h[6 + 8 * i:14 + 8 * i], 16) for i in range(13)]
        mode, fsize, rmaj, rmin, nsz = f[1], f[6], f[9], f[10], f[11]
        name_end = pos + 110 + nsz - 1
        if raw[name_end] != 0:
            raise ValueError(f"name not NUL-terminated at byte {pos}")
        name = raw[pos + 110:name_end].decode()
        pos += 110 + nsz
        pos += (4 - pos % 4) % 4
        data = raw[pos:pos + fsize]
        if len(data) != fsize:
            raise ValueError(f"{name}: data runs past the end of the archive")
        pos += fsize
        pos += (4 - pos % 4) % 4
        if name == "TRAILER!!!":
            break
        ents[name] = (mode, data, (rmaj, rmin))
        if owners is not None:
            owners[name] = (f[2], f[3])
        order.append(name)
    seen = set()
    for name in order:
        parent = name.rsplit("/", 1)[0] if "/" in name else None
        if parent and parent not in seen:
            raise ValueError(f"{name}: parent directory {parent} not before it")
        seen.add(name)
    return ents, pos


def describe(mode, data, rdev):
    if stat.S_ISDIR(mode):
        return "dir"
    if stat.S_ISLNK(mode):
        return "-> " + data.decode(errors="replace")
    if stat.S_ISCHR(mode):
        return "chr %d:%d" % rdev
    if stat.S_ISBLK(mode):
        return "blk %d:%d" % rdev
    return f"file {len(data)} B"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("archive")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--expect", nargs="*", default=[])
    ap.add_argument("--absent", nargs="*", default=[])
    a = ap.parse_args()
    raw = open(a.archive, "rb").read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    elif raw[:2] == b"\x5d\x00":
        raw = lzma.decompress(raw, format=lzma.FORMAT_ALONE)
    try:
        ents, end = parse(raw)
    except ValueError as e:
        sys.exit(f"INVALID: {e}")
    print(f"valid newc archive: {len(ents)} entries, {end} of {len(raw)} bytes used")
    ok = True
    for name in a.expect:
        if name in ents:
            print(f"  ok      {name:40s} {oct(ents[name][0] & 0o7777)} {describe(*ents[name])}")
        else:
            print(f"  MISSING {name}")
            ok = False
    for name in a.absent:
        if name in ents:
            print(f"  PRESENT {name} (expected absent)")
            ok = False
        else:
            print(f"  ok      {name} absent")
    if a.list:
        for name, (mode, data, rdev) in ents.items():
            print(f"{oct(mode & 0o7777)} {name} {describe(mode, data, rdev)}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
