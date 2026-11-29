#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Back up a stock M7350(EU) v5.3 and manage its OpenWrt storage over USB SSH."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

SSH = ["ssh", "-T", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15",
       "-o", "ServerAliveCountMax=3"]
OPENWRT = SSH + ["root@192.168.1.1"]
STORAGE = SSH + ["-o", "HostKeyAlias=m7350-storage-ram", "-o", "StrictHostKeyChecking=accept-new", "-o", "BatchMode=yes",
                 "root@192.168.3.1", "m7350-storage"]
PARTITIONS = (
    ("sbl", 10), ("mibib", 10), ("efs2", 96), ("tz", 6), ("rpm", 3), ("aboot", 5),
    ("boot", 63), ("scrub", 95), ("modem", 290), ("misc", 81), ("recovery", 62),
    ("fota", 12), ("recoveryfs", 121), ("sec", 2), ("system", 1192),
)
STOCK_BOOT = "a2473004e9eb47aecb022a1a42cea17c49a74abff8c81eab303342699af97b25"
STOCK_IMAGE = "243ed82b5b16e77c2235f4c344250fa0786d987fc0e8776b703280700547d35b"
BOOT_SIZE = 8257536
IMAGE_SIZE = 4524032
SYSTEM_SIZE = 156237824
VOLUMES = (("rootfs.vol", 438 * 126976), ("usrfs.vol", 90 * 126976), ("cachefs.vol", 620 * 126976))
HEX = r"[0-9a-f]{64}"


def reply(command):
    return subprocess.check_output(command, encoding="ascii").strip()


def file_hash(path, size):
    with path.open("rb") as stream:
        if os.fstat(stream.fileno()).st_size != size:
            raise ValueError(f"Incorrect size for {path.name}. Expected {size} bytes.")
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def receive(path, size, read_command, hash_command, device_path=None):
    print(f"Saving and verifying {path.name} ({size} bytes)...", flush=True)
    partial = path.with_suffix(path.suffix + ".partial")
    with partial.open("xb") as stream:
        subprocess.run(read_command, stdout=stream, check=True)
    digest = file_hash(partial, size)
    # sha256sum includes the device path. The maintenance helper returns just the digest.
    expected = digest + (r"\s+\*?" + re.escape(device_path) if device_path else "")
    if not re.fullmatch(expected, reply(hash_command)):
        raise ValueError(f"{path.name} differs from the independent device readback.")
    partial.rename(path)
    return digest


def backup_unit():
    # Use the same identifier selection as the USB maintenance image.
    values = re.findall(r"(?:^|\s)androidboot\.serialno=([^\s]+)", reply(OPENWRT + ["cat", "/proc/cmdline"]))
    serial = values[-1] if values else reply(OPENWRT + ["cat", "/sys/devices/soc0/serial_number"])
    if not serial:
        raise ValueError("Could not identify the connected hotspot.")
    return hashlib.sha256(serial.encode("ascii")).hexdigest()


def backup_stock():
    layout = reply(OPENWRT + ["cat", "/proc/mtd"])
    expected = [["dev:", "size", "erasesize", "name"]]
    for index, (name, blocks) in enumerate(PARTITIONS):
        expected.append([f"mtd{index}:", f"{blocks * 131072:08x}", "00020000", f'"{name}"'])
    if [line.split() for line in layout.splitlines()] != expected:
        raise ValueError("Unexpected partition map. The M7350(EU) v5.3 layout is required.")

    unit = backup_unit()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = Path(tempfile.mkdtemp(prefix=f"m7350-backup-{stamp}-", dir="."))
    print(f"Saving stock backups in {folder.resolve()}", flush=True)
    (folder / "proc-mtd.txt").write_text(layout + "\n", encoding="ascii")
    hashes = {}
    with (folder / "SHA256SUMS").open("x", encoding="ascii") as sums, \
            (folder / "coverage.txt").open("x", encoding="ascii") as coverage:
        coverage.write("Skipped mtd1 (mibib) and mtd2 (efs2). Raw reads hang in the v5 NAND driver.\n")
        for index, (_, blocks) in enumerate(PARTITIONS):
            if index in (1, 2):
                continue
            part = f"/dev/mtd{index}"
            path = folder / f"mtd{index}.bin"
            digest = receive(path, blocks * 131072, OPENWRT + ["cat", part],
                             OPENWRT + ["sha256sum", part], part)
            sums.write(f"{digest}  {path.name}\n")
            hashes[index] = digest
        coverage.write("13/15 raw partitions verified (13/13 readable).\n")
    if hashes[6] != STOCK_BOOT:
        raise ValueError("The saved boot partition differs from the tested EU 181220 image. Stop here.")
    if reply(OPENWRT + ["cat", "/sys/class/mtd/mtd6/bad_blocks"]) != "0":
        raise ValueError("Expected zero bad blocks in boot. Stop here.")
    if backup_unit() != unit:
        raise ValueError("The connected hotspot changed during backup.")
    identity = {"format": "m7350-raw-1", "unit": unit, "system_sha256": hashes[14]}
    (folder / "stock-source.json").write_text(json.dumps(identity) + "\n", encoding="ascii")
    print(f"PASS: 13/13 readable partitions verified, stock boot matches, zero bad boot blocks. Keep {folder}.")


def backup_storage(folder, unit):
    if os.path.lexists(folder):
        raise ValueError(f"{folder} already exists. Keep the existing backup or select another --backup-dir.")
    folder.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=folder.name + ".partial-", dir=folder.parent))
    hashes = []
    for index, (name, size) in enumerate(VOLUMES):
        args = [unit, str(index)]
        hashes.append(receive(temp / name, size, STORAGE + ["read", *args], STORAGE + ["hash", *args]))
    manifest = {"format": "m7350-storage-1", "unit": unit, "hashes": hashes}
    (temp / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="ascii")
    temp.rename(folder)
    print(f"PASS: three logical volume backups verified in {folder.resolve()}")


def verified_manifest(folder, unit=None):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8-sig"))
    if (not isinstance(manifest, dict) or manifest.get("format") != "m7350-storage-1"
            or not isinstance(manifest.get("unit"), str) or not re.fullmatch(HEX, manifest["unit"])
            or (unit is not None and manifest["unit"] != unit)):
        raise ValueError("Backup manifest does not match this unit or format.")
    hashes = manifest.get("hashes")
    if not isinstance(hashes, list) or len(hashes) != len(VOLUMES):
        raise ValueError("Expected three volume hashes in the backup manifest.")
    for (name, size), digest in zip(VOLUMES, hashes):
        if not isinstance(digest, str) or not re.fullmatch(HEX, digest) or file_hash(folder / name, size) != digest:
            raise ValueError(f"Backup checksum mismatch for {name}.")
    return manifest


def maintenance_status():
    status = re.fullmatch(f"M7350-STORAGE-1 ({HEX}) (original|partial|expanded)", reply(STORAGE + ["status"]))
    if not status:
        raise ValueError("Unexpected reply from the USB maintenance image.")
    unit, layout = status.groups()
    print(f"USB maintenance is ready. System volume layout is {layout}.", flush=True)
    return unit, layout


def storage(action, folder):
    unit, layout = maintenance_status()
    if action == "backup-storage":
        if layout != "original":
            raise ValueError("The original three volumes are required for a new backup.")
        backup_storage(folder, unit)
        return

    hashes = verified_manifest(folder, unit)["hashes"]
    if action == "reclaim":
        subprocess.run(STORAGE + ["reclaim", unit, *hashes], check=True)
        return
    restore_volumes(unit, folder, hashes)


def restore_volumes(unit, folder, hashes):
    plan = reply(STORAGE + ["restore-begin", unit, *hashes]).splitlines()
    print("\n".join(plan), flush=True)
    if "ALREADY-RESTORED" in plan:
        return
    for index, (name, _) in enumerate(VOLUMES):
        if f"WRITE {index}" in plan:
            print(f"Restoring {name}...", flush=True)
            with (folder / name).open("rb") as stream:
                subprocess.run(STORAGE + ["restore-write", unit, str(index), hashes[index]], stdin=stream, check=True)
    subprocess.run(STORAGE + ["restore-finish", unit, *hashes], check=True)


def raw_backup(folder):
    if folder is None:
        matches = [p for p in Path.cwd().glob("m7350-backup-*")
                   if (p / "mtd6.bin").is_file() and (p / "mtd14.bin").is_file()]
        if len(matches) != 1:
            raise ValueError("Select the original pre-install backup with -RawDir.")
        folder = matches[0]
    sums = (folder / "SHA256SUMS").read_text(encoding="utf-8-sig")
    hashes = {}
    for name in ("mtd6.bin", "mtd14.bin"):
        found = re.findall(r"^([0-9a-fA-F]{64})[ \t]+\*?" + re.escape(name) + "$", sums, re.MULTILINE)
        if len(found) != 1:
            raise ValueError(f"Expected one verified {name} entry in the original SHA256SUMS.")
        hashes[name] = found[0].lower()
    if hashes["mtd6.bin"] != STOCK_BOOT or file_hash(folder / "mtd6.bin", BOOT_SIZE) != STOCK_BOOT:
        raise ValueError("The raw boot backup does not match the verified EU 181220 boot partition.")
    return folder, hashes["mtd14.bin"]


def check_factory_settings(folder, raw_hash, unit, factory_settings, later_settings):
    identity = folder / "stock-source.json"
    if identity.exists():
        expected = {"format": "m7350-raw-1", "unit": unit, "system_sha256": raw_hash}
        if json.loads(identity.read_text(encoding="utf-8-sig")) != expected:
            raise ValueError("The raw system backup and maintenance backup do not match.")
    elif factory_settings != later_settings:
        raise ValueError("Cannot pair these older backups. Keep both folders for inspection.")


def prepared_stock(folder, unit, later_settings):
    from m7350_stock import check_clean_cache

    manifest = verified_manifest(folder, unit)
    hashes = manifest["hashes"]
    source = manifest.get("source_sha256")
    if not isinstance(source, str) or not re.fullmatch(HEX, source):
        raise ValueError("Expected stock volumes prepared from the pre-install raw system backup.")
    check_factory_settings(folder, source, unit, hashes[1], later_settings)
    if file_hash(folder / "boot.img", IMAGE_SIZE) != STOCK_IMAGE:
        raise ValueError("Prepared stock boot image checksum mismatch.")
    check_clean_cache(folder / "cachefs.vol")
    return source, hashes


def prepare_stock(args, unit, later_settings):
    from m7350_stock import extract

    raw, source = raw_backup(args.raw_dir)
    folder = args.test_dir / "stock"
    if folder.exists():
        prepared, hashes = prepared_stock(folder, unit, later_settings)
        check_factory_settings(raw, source, unit, hashes[1], later_settings)
        if prepared != source or file_hash(raw / "mtd14.bin", SYSTEM_SIZE) != source:
            raise ValueError("Prepared stock files differ from the original raw backup.")
        print("PASS: the verified clean stock set is already prepared.")
        return
    folder.parent.mkdir(parents=True, exist_ok=True)
    # TemporaryDirectory removes an incomplete extraction. Rename only verified output.
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        stage = Path(temp) / "stock"
        stage.mkdir(mode=0o700)
        with (raw / "mtd6.bin").open("rb") as boot:
            (stage / "boot.img").write_bytes(boot.read(IMAGE_SIZE))
        if file_hash(stage / "boot.img", IMAGE_SIZE) != STOCK_IMAGE:
            raise ValueError("Incorrect short stock boot image.")
        extract(raw / "mtd14.bin", stage, source, VOLUMES)
        hashes = [file_hash(stage / name, size) for name, size in VOLUMES]
        check_factory_settings(raw, source, unit, hashes[1], later_settings)
        identity = raw / "stock-source.json"
        if identity.exists():
            (stage / identity.name).write_bytes(identity.read_bytes())
        manifest = {"format": "m7350-storage-1", "unit": unit, "hashes": hashes, "source_sha256": source}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="ascii")
        stage.rename(folder)
    print(f"PASS: clean stock boot, rootfs, usrfs and cachefs prepared on the PC from {source}.")


def stock(args):
    owner = verified_manifest(args.storage_backup)
    unit = owner["unit"]
    later_settings = owner["hashes"][1]
    if args.step == "Prepare":
        prepare_stock(args, unit, later_settings)
        return
    current, _ = maintenance_status()
    if current != unit:
        raise ValueError("This hotspot does not match the private backup.")
    if reply(STORAGE + ["stock-test-version"]) != "M7350-STOCK-TEST-1":
        raise ValueError("Boot the storage RAM image from this kit.")
    folder = args.test_dir / "stock"
    _, hashes = prepared_stock(folder, unit, later_settings)
    if args.step == "RestoreStock":
        restore_volumes(unit, folder, hashes)
        subprocess.run(STORAGE + ["inspect-stock", unit], check=True)
        print("PASS: factory volumes restored from original raw backup; clean stock cache and filesystems checked.")
        return
    if reply(STORAGE + ["snapshot-hash", unit, "boot"]) != STOCK_BOOT:
        raise ValueError("Boot readback mismatch. Keep maintenance running.")
    for i, digest in enumerate(hashes):
        if reply(STORAGE + ["hash", unit, str(i)]) != digest:
            raise ValueError(f"Fresh readback differs for factory volume {i}.")
    subprocess.run(STORAGE + ["inspect-stock", unit], check=True)
    print(f"PASS: CheckStockBoot full mtd6 {STOCK_BOOT}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("backup-stock", help="save the 13 readable stock partitions and check boot")
    factory = commands.add_parser("stock", help="return the hotspot to its pre-install TP-Link software and settings")
    factory.add_argument("step", choices=("Prepare", "RestoreStock", "CheckStockBoot"))
    factory.add_argument("-RawDir", "--raw-dir", type=Path, help="original m7350-backup-… folder (Prepare)")
    factory.add_argument("-StorageBackup", "--storage-backup", type=Path, default=Path("m7350-storage-backup"))
    factory.add_argument("-TestDir", "--test-dir", type=Path, default=Path("m7350-stock-test-data"))
    for action, help_text in (("backup-storage", "save and verify the three original UBI volumes"),
                              ("reclaim", "expand OpenWrt using the verified storage backup"),
                              ("restore", "restore the original volume layout from the storage backup")):
        p = commands.add_parser(action, help=help_text)
        p.add_argument("--backup-dir", type=Path, default=Path("m7350-storage-backup"),
                       help="storage backup folder (default: m7350-storage-backup)")
    args = parser.parse_args()
    if args.action == "backup-stock":
        backup_stock()
    elif args.action == "stock":
        stock(args)
    else:
        storage(args.action, args.backup_dir)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Stopped: {error}")
    except KeyboardInterrupt:
        sys.exit("Interrupted.")
