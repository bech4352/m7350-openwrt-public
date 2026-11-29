# SPDX-License-Identifier: GPL-2.0-only
"""Construct the persistent loader, reproducible root tar and bounded installer batches."""
import gzip
import hashlib
import io
import lzma
import stat
import tarfile
from pathlib import Path, PurePosixPath

from mkbootimg import build
from ramdisk import Cpio

ROOT = Path(__file__).resolve().parents[1]
DEVICE = ROOT / "device/persistent"
VERSION = "m7350-eu-v53-ubifs-1"
VENDOR = "usr/lib/m7350/vendor"
MAX_BATCH = 1280 * 1024


def make_loader(header, parts, files, owners):
    cpio = Cpio()
    for name, (mode, data, dev) in files.items():
        if name == "init":
            data = (DEVICE / "init").read_bytes()
        cpio._entry(name, mode, data, *owners[name], rdev=dev)
    ramdisk = lzma.compress(cpio.finish(), format=lzma.FORMAT_ALONE,
                            filters=[{"id": lzma.FILTER_LZMA1, "preset": 9, "dict_size": 1024 * 1024}])
    image = build(parts["kernel"], ramdisk=ramdisk, dt=parts["dt.img"],
                  **{k: header[k] for k in ("cmdline", "name", "kernel_addr", "ramdisk_addr",
                                             "second_addr", "tags_addr", "page_size")})
    if len(image) > 0x7e0000:
        raise ValueError("Loader exceeds the v5.3 boot partition")
    return image


def replace_once(data, old, new):
    if data.count(old) != 1:
        raise ValueError(f"Unexpected compact image content near {old!r}")
    return data.replace(old, new)


def root_files(files, binaries):
    files = dict(files)
    del files["init"]
    def regular(name, data, perm):
        files[name] = (stat.S_IFREG | perm, data, (0, 0))

    probe = "usr/sbin/m7350-modem-test.sh"
    data = replace_once(files[probe][1],
                        b'system_vol=$(volume_for "$system_mtd" rootfs) || fail "Stock rootfs is not attached"\n'
                        b'mount_readonly "$system_vol" "$stock"',
                        b'if [ ! -e "$stock" ] && [ ! -L "$stock" ]; then\n'
                        b'\tln -s /usr/lib/m7350/vendor "$stock"\nfi\n'
                        b'[ "$(readlink "$stock")" = /usr/lib/m7350/vendor ] || fail "Unexpected runtime path"')
    data = replace_once(data, b"Stock rootfs mounted read-only", b"Using the local modem runtime")
    data = replace_once(data, b"Installed RAM-only links to the stock firmware", b"Linked the modem firmware")
    regular(probe, data, 0o755)
    # switch_root has already mounted the writable UBIFS. Do not let fstools
    # search for a different rootfs_data volume before or after normal startup.
    for path, call in (("lib/preinit/80_mount_root", b'\tmount_root start "$(compose_rootfs_mount_options)"\n'),
                       ("etc/init.d/done", b"\tmount_root done\n")):
        mode, data, dev = files[path]
        files[path] = (mode, replace_once(data, call, b""), dev)
    regular("etc/m7350-root-version", (VERSION + "\n").encode(), 0o644)
    regular("usr/sbin/m7350-persistence-check", (ROOT / "scripts/tests/m7350-persistence-check").read_bytes(), 0o755)
    directories = {VENDOR + "/etc/init.d"}
    for path in binaries:
        directories.add(str(PurePosixPath(VENDOR, path).parent))
    for path in sorted({str(p) for d in directories for p in (PurePosixPath(d), *PurePosixPath(d).parents) if str(p) != "."}):
        files.setdefault(path, (stat.S_IFDIR | 0o755, b"", (0, 0)))
    for name, data in sorted(binaries.items()):
        regular(f"{VENDOR}/{name}", data, 0o755)
    return files


def root_tar(files, owners):
    # Use archive metadata, including device nodes and service UIDs, without
    # needing root on the build host. Emit directory entries before their files.
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for name, (mode, data, dev) in sorted(files.items()):
            entry = tarfile.TarInfo(name)
            entry.uid, entry.gid = owners.get(name, (0, 0))
            entry.mode = stat.S_IMODE(mode)
            if stat.S_ISLNK(mode):
                entry.type, entry.linkname = tarfile.SYMTYPE, data.decode()
            elif stat.S_ISDIR(mode):
                entry.type = tarfile.DIRTYPE
            elif stat.S_ISCHR(mode) or stat.S_ISBLK(mode):
                entry.type = tarfile.CHRTYPE if stat.S_ISCHR(mode) else tarfile.BLKTYPE
                entry.devmajor, entry.devminor = dev
            elif stat.S_ISREG(mode):
                entry.size = len(data)
            else:
                raise ValueError(f"Unexpected file type: {name}")
            tar.addfile(entry, io.BytesIO(data) if entry.isfile() else None)
    return stream.getvalue()


def make_installer(archive):
    # Separate complete tar members. The running hotspot needs RAM for just
    # one slice, and verifies all its headers and contents before extraction.
    raw = gzip.decompress(archive)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
        offsets = [member.offset for member in tar]
    boundaries = [0]
    for start, end in zip(offsets, offsets[1:] + [len(raw)]):
        if end - start > MAX_BATCH or start % 512 or end % 512:
            raise ValueError(f"Tar member at {start} does not fit a staging batch")
        if end - boundaries[-1] > MAX_BATCH:
            boundaries.append(start)
    boundaries.append(len(raw))
    commands = []
    for start, end in zip(boundaries, boundaries[1:]):
        digest = hashlib.sha256(raw[start:end]).hexdigest()
        commands.append(f"batch {(end - start) // 512} {digest}")
    batches = "\n".join(commands).encode()
    installer = (DEVICE / "stage-root.sh").read_bytes()
    for marker, value in ((b"@ROOT_SHA256@", hashlib.sha256(archive).hexdigest().encode()),
                          (b"@PLAN_ID@", hashlib.sha256(batches).hexdigest().encode()),
                          (b"@BATCH_COUNT@", str(len(commands)).encode()),
                          (b"@BATCH_COMMANDS@", batches)):
        installer = replace_once(installer, marker, value)
    return installer
