#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise offline stock preparation in both clients with synthetic UBI data."""
import argparse
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import m7350_stock as ubi

VOLUMES = (("rootfs.vol", 438 * ubi.LEB), ("usrfs.vol", 90 * ubi.LEB), ("cachefs.vol", 620 * ubi.LEB))
UNIT = hashlib.sha256(b"example-unit-A").hexdigest()


def block(volume, lnum, contents):
    data = bytearray(ubi.ERASED)
    ec = bytearray(64)
    ec[:5] = b"UBI#\x01"
    struct.pack_into(">III", ec, 16, ubi.VID, ubi.DATA, 1)
    struct.pack_into(">I", ec, 60, ubi.crc(ec[:60]))
    data[:64] = ec
    vid = bytearray(64)
    vid[:6] = b"UBI!\x01\x01"
    struct.pack_into(">II", vid, 8, volume, lnum)
    struct.pack_into(">I", vid, 60, ubi.crc(vid[:60]))
    data[ubi.VID:ubi.VID + 64] = vid
    data[ubi.DATA:ubi.DATA + len(contents)] = contents
    return data


def make_raw(path):
    table = bytearray()
    for i in range(128):
        entry = bytearray(172)
        if i < len(VOLUMES):
            name, size = VOLUMES[i]
            label = name[:-4].encode()
            struct.pack_into(">IIIBBH", entry, 0, size // ubi.LEB, 1, 0, 1, 0, len(label))
            entry[16:16 + len(label)] = label
        struct.pack_into(">I", entry, 168, ubi.crc(entry[:168]))
        table.extend(entry)

    with path.open("wb") as f:
        for lnum in (0, 1):
            f.write(block(ubi.LAYOUT, lnum, table))
        for i, (_, size) in enumerate(VOLUMES):
            sb = bytearray(4096)
            struct.pack_into("<I", sb, 0, 0x06101831)
            struct.pack_into("<I", sb, 16, len(sb))
            sb[20] = 6
            struct.pack_into("<IIII", sb, 32, 2048, ubi.LEB, size // ubi.LEB, size // ubi.LEB)
            struct.pack_into("<I", sb, 4, ubi.crc(sb[8:]))
            f.write(block(i, 0, sb))
        for _ in range(ubi.PEBS - 2 - len(VOLUMES)):
            f.write(ubi.ERASED)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test(tmp, stock_zip, pwsh):
    raw = tmp / "raw"
    owner = tmp / "volumes"
    raw.mkdir()
    owner.mkdir()
    with zipfile.ZipFile(stock_zip) as outer:
        update, = [n for n in outer.namelist() if n.endswith("_User.zip")]
        with zipfile.ZipFile(io.BytesIO(outer.read(update))) as inner:
            (raw / "mtd6.bin").write_bytes(inner.read("boot.img").ljust(8257536, b"\xff"))
    system = raw / "mtd14.bin"
    make_raw(system)
    source = sha(system)
    (raw / "SHA256SUMS").write_text(f"{sha(raw / 'mtd6.bin')}  mtd6.bin\n{source}  mtd14.bin\n")
    ubi.extract(system, owner, source, VOLUMES)
    settings = owner / "usrfs.vol"
    # Simulate the settings journal changing between the two backups.
    with settings.open("r+b") as f:
        f.seek(-1, 2)
        f.write(b"\x01")
    hashes = [sha(owner / name) for name, _ in VOLUMES]
    manifest = {"format": "m7350-storage-1", "unit": UNIT, "hashes": hashes}
    (owner / "manifest.json").write_text(json.dumps(manifest))
    identity = {"format": "m7350-raw-1", "unit": UNIT, "system_sha256": source}
    path = raw / "stock-source.json"
    commands = [[sys.executable, str(ROOT / "scripts/m7350-install.py"), "stock"]]
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp / "config"), XDG_DATA_HOME=str(tmp / "data"),
               XDG_CACHE_HOME=str(tmp / "cache"), POWERSHELL_TELEMETRY_OPTOUT="1", NO_COLOR="1")
    if pwsh:
        commands.append([pwsh, "-NoProfile", "-NonInteractive", "-File", str(ROOT / "scripts/m7350-stock-test.ps1")])
    for i, command in enumerate(commands):
        output = tmp / f"prepared {i}"
        def run(expect, ok):
            result = subprocess.run(command + ["Prepare", "-RawDir", str(raw), "-StorageBackup", str(owner),
                                               "-TestDir", str(output)], capture_output=True, env=env, text=True, timeout=120)
            text = result.stdout + result.stderr
            if (result.returncode == 0) != ok or expect not in text:
                raise AssertionError(f"Expected {expect!r}, exit={result.returncode}: {text}")
        if path.exists():
            path.unlink()
        run("Cannot pair these older backups", False)
        for field in ("unit", "system_sha256"):
            path.write_text(json.dumps(dict(identity, **{field: "0" * 64})))
            run("do not match", False)
            assert not (output / "stock").exists()
        path.write_text(json.dumps(identity))
        run("clean stock boot", True)
        assert json.loads((output / "stock/stock-source.json").read_text()) == identity
        run("already prepared", True)
        (output / "stock/stock-source.json").write_text(json.dumps(dict(identity, unit="0" * 64)))
        run("do not match", False)
        # An old backup with matching settings still works without an identity record.
        shutil.rmtree(output)
        path.unlink()
        with settings.open("r+b") as f:
            f.seek(-1, 2)
            f.write(b"\xff")
        (owner / "manifest.json").write_text(json.dumps(dict(manifest, hashes=[sha(owner / n) for n, _ in VOLUMES])))
        run("clean stock boot", True)
        with settings.open("r+b") as f:
            f.seek(-1, 2)
            f.write(b"\x01")
        (owner / "manifest.json").write_text(json.dumps(manifest))
        shutil.rmtree(output)
    print("PASS: local backup pairing, wrong-unit rejection, changed settings, cached verification and older backups.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock_zip", type=Path)
    parser.add_argument("--pwsh", default=os.environ.get("PWSH") or shutil.which("pwsh"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        test(Path(tmp), args.stock_zip, args.pwsh)
