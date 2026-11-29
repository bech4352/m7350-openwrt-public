# SPDX-License-Identifier: GPL-2.0-only
"""Assemble the v5.3 USB storage maintenance RAM image."""
import lzma
import stat
from pathlib import Path, PurePosixPath

from apk_extract import entries
from mkbootimg import build
from persistent import replace_once
from ramdisk import Cpio

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {
    "tar-1.35-r1.apk": ("3ddf6dfa8040e2d8800556ffa3d47eb5e56c118b7b362f15c35baf30b3be1178",
                         "usr/libexec/tar-gnu", "usr/libexec/tar-gnu"),
    "libacl-2.3.2-r2.apk": ("ff871b6c1a2d6965b131cb254fc988f59d242c204675d7eb80157301a11ba91a",
                             "usr/lib/libacl.so.1.1.2302", "usr/lib/libacl.so.1"),
    "libattr-2.5.2-r3.apk": ("ec585797f180ae6a5d5b94e81a82d1563ce6a85fee8dfd5ea39730f545a91c6b",
                              "usr/lib/libattr.so.1.1.2502", "usr/lib/libattr.so.1"),
}


def maintenance_image(hdr, parts, base_files, owners, stock_files, packages):
    files = dict(base_files)

    def add(name, data, mode=0o755):
        for parent in reversed(PurePosixPath(name).parents):
            if str(parent) != ".":
                files.setdefault(str(parent), (stat.S_IFDIR | 0o755, b"", (0, 0)))
        files[name] = (stat.S_IFREG | mode, data, (0, 0))

    # USB, DHCP and Dropbear start in RAM even with an empty system UBI.
    # Disable the normal LTE/Wi-Fi startup and fstools' writable-root search.
    for name in ["etc/rc.d/S95m7350-lte", "etc/rc.d/S96m7350-display", "etc/rc.d/S50uhttpd",
                 "etc/rc.d/S12rpcd", "etc/rc.d/S80ucitrack", "etc/uci-defaults/91-m7350-wireless",
                 "etc/uci-defaults/92-m7350-lte", "etc/uci-defaults/93-m7350-lte-auto"]:
        del files[name]
    for name, old, new in [
        ("lib/preinit/80_mount_root", b'\tmount_root start "$(compose_rootfs_mount_options)"\n', b""),
        ("etc/init.d/done", b"\tmount_root done\n", b""),
        ("etc/uci-defaults/90-m7350-ramboot", b"option ipaddr '192.168.1.1'", b"option ipaddr '192.168.3.1'"),
    ]:
        mode, data, dev = files[name]
        files[name] = (mode, replace_once(data, old, new), dev)
    add("etc/m7350-storage-ram", b"m7350-eu-v53-storage-1\n", 0o444)
    add("usr/sbin/m7350-storage", (ROOT / "device/storage/m7350-storage").read_bytes())
    for name, data in stock_files.items():
        add("usr/lib/m7350-storage/" + name, data)
    for name, (_, member, install) in PACKAGES.items():
        raw = packages[name]
        data, = (data for kind, path, _, data in entries(raw) if kind == "file" and path == member)
        add(install, data)
    cpio = Cpio()
    for name, (mode, data, dev) in files.items():
        cpio._entry(name, mode, data, *owners.get(name, (0, 0)), rdev=dev)
    rd = lzma.compress(cpio.finish(), format=lzma.FORMAT_ALONE,
                       filters=[{"id": lzma.FILTER_LZMA1, "preset": 9, "dict_size": 1 << 20}])
    if len(rd) > 8 << 20:
        raise ValueError("Maintenance ramdisk exceeds the LK load window")
    img = build(parts["kernel"], rd, parts["dt.img"], **{k: hdr[k] for k in
                ("cmdline", "name", "kernel_addr", "ramdisk_addr", "second_addr", "tags_addr", "page_size")})
    return img
