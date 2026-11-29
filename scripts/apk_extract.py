#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Extract an OpenWrt apk v3 (ADB) package without apk-tools.

Usage: scripts/apk-extract.py PACKAGE.apk OUTDIR    extract files
       scripts/apk-extract.py PACKAGE.apk           list files

Supports the uncompressed ("ADB.") and deflate ("ADBd") containers. Only
regular files, directories and symlinks are created; ownership and mode
bits come from the package ACLs where present (mode only).
"""
import os
import struct
import sys
import zlib

T_SPECIAL, T_INT, T_INT32, T_INT64 = 0x0, 0x1, 0x2, 0x3
T_BLOB8, T_BLOB16, T_BLOB32, T_ARRAY, T_OBJECT = 0x8, 0x9, 0xA, 0xD, 0xE
B_ADB, B_SIG, B_DATA, B_EXT = 0, 1, 2, 3
PKG_PATHS = 2
DI_NAME, DI_ACL, DI_FILES = 1, 2, 3
FI_NAME, FI_ACL, FI_SIZE, FI_TARGET = 1, 2, 3, 6
ACL_MODE = 1


def container(raw):
    if raw[:4] == b"ADB.":
        return raw
    if raw[:4] == b"ADBd":
        return zlib.decompressobj(-15).decompress(raw[4:])
    raise ValueError("not an apk v3 package")


class Adb:
    def __init__(self, buf):
        self.b = buf

    def val(self, v):
        t, off = v >> 28, v & 0x0FFFFFFF
        if t == T_SPECIAL:
            return None
        if t == T_INT:
            return off
        if t == T_INT32:
            return struct.unpack_from("<I", self.b, off)[0]
        if t == T_INT64:
            return struct.unpack_from("<Q", self.b, off)[0]
        if t in (T_BLOB8, T_BLOB16, T_BLOB32):
            fmt, hl = {T_BLOB8: ("<B", 1), T_BLOB16: ("<H", 2), T_BLOB32: ("<I", 4)}[t]
            n = struct.unpack_from(fmt, self.b, off)[0]
            return bytes(self.b[off + hl:off + hl + n])
        if t in (T_ARRAY, T_OBJECT):
            n = struct.unpack_from("<I", self.b, off)[0]
            items = struct.unpack_from(f"<{n}I", self.b, off)
            return ("arr" if t == T_ARRAY else "obj", items)  # items[0] is the count
        raise ValueError(f"unknown adb type {t:#x}")

    def obj(self, v, i):
        _, items = self.val(v)
        return items[i] if i < len(items) else 0

    def arr(self, v):
        if v == 0:
            return []
        return list(self.val(v)[1][1:])


def parse(raw):
    d = container(raw)
    if d[:4] != b"ADB.":
        raise ValueError("bad ADB header")
    pos, meta, data = 8, None, {}
    while pos < len(d):
        ts = struct.unpack_from("<I", d, pos)[0]
        btype, size = ts >> 30, ts & 0x3FFFFFFF
        hdr = 4
        if btype == B_EXT:
            btype, size = struct.unpack_from("<I", d, pos + 4)[0], struct.unpack_from("<Q", d, pos + 8)[0]
            hdr = 16
        body = d[pos + hdr:pos + size]
        if btype == B_ADB:
            meta = body
        elif btype == B_DATA:
            pi, fi = struct.unpack_from("<II", body, 0)
            data[(pi, fi)] = body[8:]
        pos += (size + 7) & ~7
    if meta is None:
        raise ValueError("no metadata block")
    return Adb(meta), data


def entries(raw):
    a, data = parse(raw)
    # The ADB block starts with a 4-byte version header, then the root value.
    root = struct.unpack_from("<I", a.b, 4)[0]
    out = []
    for pi, pv in enumerate(a.arr(a.obj(root, PKG_PATHS)), 1):
        dname = (a.val(a.obj(pv, DI_NAME)) or b"").decode()
        dmode = acl_mode(a, a.obj(pv, DI_ACL)) or 0o755
        out.append(("dir", dname, dmode, None))
        for fi, fv in enumerate(a.arr(a.obj(pv, DI_FILES)), 1):
            name = (a.val(a.obj(fv, FI_NAME)) or b"").decode()
            mode = acl_mode(a, a.obj(fv, FI_ACL)) or 0o644
            path = f"{dname}/{name}" if dname else name
            target = a.val(a.obj(fv, FI_TARGET))
            if target:
                # symlink targets are stored as the 2-byte mode + target
                out.append(("link", path, mode, target[2:].decode()))
            else:
                out.append(("file", path, mode, data.get((pi, fi), b"")))
    return out


def acl_mode(a, v):
    if not v:
        return None
    return a.val(a.obj(v, ACL_MODE))


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    ents = entries(open(sys.argv[1], "rb").read())
    if len(sys.argv) == 2:
        for kind, path, mode, extra in ents:
            print(f"{kind:4} {mode & 0o7777:04o} {path}" + (f" -> {extra}" if kind == "link" else ""))
        return
    out = sys.argv[2]
    for kind, path, mode, extra in ents:
        dst = os.path.join(out, path)
        if kind == "dir":
            os.makedirs(dst, exist_ok=True)
        elif kind == "link":
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.lexists(dst):
                os.unlink(dst)
            os.symlink(extra, dst)
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as f:
                f.write(extra)
            os.chmod(dst, mode & 0o7777)


if __name__ == "__main__":
    main()
