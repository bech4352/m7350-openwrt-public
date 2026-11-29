# SPDX-License-Identifier: GPL-2.0-only
"""Assemble the Linux newc initramfs using guest paths and guest file modes."""
import io
import posixpath
import stat
import tarfile

LEAN_INIT = b"""#!/bin/sh
# Start OpenWrt directly from the initramfs (no copy to a second tmpfs).
# The vendor kernel has no console driver (CONFIG_SERIAL_MSM_HSL_CONSOLE is
# off), so /dev/console cannot be opened and PID 1 starts with no stdin,
# stdout or stderr. Give OpenWrt defined stdio: input from /dev/null,
# output into the kernel log.
exec </dev/null >/dev/kmsg 2>&1
export INITRAMFS=1
# OpenWrt 25.12's ubusd calls getrandom(GRND_INSECURE), which needs Linux
# 5.6; the vendor kernel is 3.18. Load the compat shim into every process.
[ -e /lib/libgetrandom-compat.so ] && export LD_PRELOAD=/lib/libgetrandom-compat.so
exec /sbin/init
"""
SERIAL_LOGIN = b"ttyHSL0::askfirst:/usr/libexec/login.sh\n"
DROP_PREFIXES = ("lib/modules/", "etc/modules.d/", "etc/modules-boot.d/")
DROP_SERVICES = ("firewall",)
# ujail needs namespace features newer than the 3.18 vendor kernel
# ("jail: failed to clone/fork: Invalid argument", dnsmasq crash-loops);
# without /sbin/ujail, procd runs services unjailed.
DROP_FILES = ("sbin/ujail",)

# LuCI offers encryption modes and builds its channel list only for mac80211
# radios (from hostapd features and iwinfo, neither of which exist for the
# vendor rtl8192cd driver). These edits make Network > Wireless offer WPA/
# WPA2-PSK, channels 1-13 and 802.11b/g/n with HT20/HT40 for type
# rtl8192cd. Each original string must occur exactly once.
WIRELESS_JS = "www/luci-static/resources/view/network/wireless.js"
LUCI_PATCHES = {
    WIRELESS_JS: [
        ("const has_hostapd=L.hasSystemFeature('hostapd');",
         "const has_hostapd=L.hasSystemFeature('hostapd')||hwtype=='rtl8192cd';"),
        ("if(hwtype=='mac80211'){const has_supplicant",
         "if(hwtype=='mac80211'||hwtype=='rtl8192cd'){const has_supplicant"),
        ("const freqlist=data[1];",
         "const rtl=uci.get('wireless',section_id,'type')=='rtl8192cd';"
         "const freqlist=(rtl&&!data[1].length)?[1,2,3,4,5,6,7,8,9,10,11,12,13]"
         ".map(c=>({band:2,channel:c,mhz:2407+5*c})):data[1];"),
        ("const hwmodelist=L.toArray(wifidevs?wifidevs.getHWModes():null)",
         "const hwmodelist=L.toArray(rtl?['b','g','n']:(wifidevs?wifidevs.getHWModes():null))"),
        ("const htmodelist=L.toArray(wifidevs?wifidevs.getHTModes():null)",
         "const htmodelist=L.toArray(rtl?['HT20','HT40']:(wifidevs?wifidevs.getHTModes():null))"),
    ],
}


def patch(name, data):
    for old, new in LUCI_PATCHES.get(name, ()):
        n = data.count(old.encode())
        if n != 1:
            raise ValueError(f"{name}: expected one match for {old!r}, found {n}")
        data = data.replace(old.encode(), new.encode())
    return data
class Cpio:
    """Minimal writer for the 'newc' cpio format used by Linux initramfs."""

    def __init__(self):
        self.buf = io.BytesIO()
        self.ino = 1
        self.names = set()

    def _entry(self, name, mode, data=b"", uid=0, gid=0, mtime=0, rdev=(0, 0)):
        if name in self.names:
            raise ValueError(f"duplicate cpio entry {name}")
        self.names.add(name)
        nb = name.encode() + b"\x00"
        fields = (self.ino, mode, uid, gid, 1, mtime, len(data), 0, 0, rdev[0], rdev[1], len(nb), 0)
        self.ino += 1
        self.buf.write(b"070701" + b"".join(b"%08x" % f for f in fields))
        self.buf.write(nb)
        self.buf.write(b"\x00" * ((4 - (110 + len(nb)) % 4) % 4))
        self.buf.write(data)
        self.buf.write(b"\x00" * ((4 - len(data) % 4) % 4))

    def dir(self, name, perm=0o755, **kw):
        self._entry(name, stat.S_IFDIR | perm, **kw)

    def file(self, name, data, perm=0o644, **kw):
        self._entry(name, stat.S_IFREG | perm, data, **kw)

    def symlink(self, name, target, **kw):
        self._entry(name, stat.S_IFLNK | 0o777, target.encode(), **kw)

    def chardev(self, name, major, minor, perm=0o600):
        self._entry(name, stat.S_IFCHR | perm, rdev=(major, minor))

    def finish(self):
        self._entry("TRAILER!!!", 0)
        return self.buf.getvalue()


def norm(name):
    name = name[2:] if name.startswith("./") else name
    return name.strip("/")


def build_initramfs(rootfs, overlay_files):
    cpio = Cpio()
    overlay_dirs = set()
    for rel in overlay_files:
        parent = posixpath.dirname(rel)
        while parent:
            overlay_dirs.add(parent)
            parent = posixpath.dirname(parent)
    have_dev = False
    rootfs_dirs = set()
    with tarfile.open(rootfs) as t:
        for m in t.getmembers():
            name = norm(m.name)
            if not name:
                continue
            if name.startswith(DROP_PREFIXES) or name in ("init",) + DROP_FILES or name in overlay_files:
                continue
            if name.startswith("etc/rc.d/") and m.issym() and \
                    posixpath.basename(m.linkname) in DROP_SERVICES:
                continue
            kw = dict(uid=m.uid, gid=m.gid, mtime=int(m.mtime))
            perm = m.mode & 0o7777
            if m.isdir():
                cpio.dir(name, perm, **kw)
                rootfs_dirs.add(name)
                have_dev |= name == "dev"
            elif m.issym():
                cpio.symlink(name, m.linkname, **kw)
            elif m.isfile() or m.islnk():
                data = t.extractfile(m).read()
                data = patch(name, data)
                if name == "etc/inittab" and SERIAL_LOGIN not in data:
                    data = data.rstrip(b"\n") + b"\n" + SERIAL_LOGIN
                cpio.file(name, data, perm, **kw)
    for rel in sorted(overlay_dirs - rootfs_dirs):
        cpio.dir(rel, 0o755)
    for rel, (kind, perm, data) in sorted(overlay_files.items()):
        if kind == "link":
            cpio.symlink(rel, data)
            continue
        cpio.file(rel, data, perm)
        if rel.startswith("etc/init.d/"):
            svc = posixpath.basename(rel)
            start = None
            for line in data.decode().splitlines():
                if line.startswith("START="):
                    start = line.split("=", 1)[1].strip()
            if start:
                cpio.symlink(f"etc/rc.d/S{start}{svc}", f"../init.d/{svc}")
    if not have_dev:
        cpio.dir("dev")
    cpio.chardev("dev/console", 5, 1, 0o600)
    cpio.chardev("dev/null", 1, 3, 0o666)
    cpio.chardev("dev/zero", 1, 5, 0o666)
    cpio.chardev("dev/kmsg", 1, 11, 0o644)
    cpio.file("init", LEAN_INIT, 0o755)
    return cpio.finish()
