#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the USB backup clients offline on a POSIX host using a synthetic SSH peer."""
import argparse
import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import runpy
PARTS = runpy.run_path(str(ROOT / "scripts/m7350-install.py"))["PARTITIONS"]
SERIAL = "example-device"


def serve(command, path):
    if path == "/proc/cmdline":
        print("console=tty0" if os.environ.get("CASE") == "fallback" else "androidboot.serialno=" + SERIAL)
    elif path == "/sys/devices/soc0/serial_number":
        print(SERIAL)
    elif path == "/proc/mtd":
        print("dev:    size   erasesize  name")
        for i, (name, blocks) in enumerate(PARTS):
            print(f'mtd{i}: {blocks * 131072:08x} 00020000 "{name}"')
    elif path == "/sys/class/mtd/mtd6/bad_blocks":
        print(0)
    else:
        index = int(path.removeprefix("/dev/mtd"))
        assert index in [0, *range(3, 15)]
        chunks = [Path(os.environ["TEST_BOOT"]).read_bytes()] if index == 6 else None
        if chunks is None:
            chunks = (bytes([index]) * 131072 for _ in range(PARTS[index][1]))
        if command == "cat":
            for data in chunks:
                sys.stdout.buffer.write(data)
        else:
            assert command == "sha256sum"
            h = hashlib.sha256()
            for data in chunks:
                h.update(data)
            print(h.hexdigest(), path, sep="  ")


def test(work, factory, pwsh):
    shim = work / "bin"
    shim.mkdir()
    ssh = shim / "ssh"
    ssh.write_text("#!/bin/sh\nexec " + shlex.join([sys.executable, str(Path(__file__).resolve()), "--ssh"]) + ' "$@"\n')
    ssh.chmod(0o755)
    boot = work / "test-boot"
    with zipfile.ZipFile(factory) as outer:
        update, = [n for n in outer.namelist() if n.endswith("_User.zip")]
        with zipfile.ZipFile(io.BytesIO(outer.read(update))) as inner:
            boot.write_bytes(inner.read("boot.img").ljust(8257536, b"\xff"))
    clients = [("cmdline", [sys.executable, str(ROOT / "scripts/m7350-install.py"), "backup-stock"])]
    if pwsh:
        clients.append(("fallback", [pwsh, "-NoProfile", "-NonInteractive", "-File", str(ROOT / "scripts/backup-m7350.ps1")]))
    for case, command in clients:
        dest = work / case
        dest.mkdir()
        env = dict(os.environ, CASE=case, PATH=str(shim), TEST_BOOT=str(boot), XDG_CONFIG_HOME=str(work / "config"),
                   XDG_DATA_HOME=str(work / "data"), XDG_CACHE_HOME=str(work / "cache"), POWERSHELL_TELEMETRY_OPTOUT="1")
        result = subprocess.run(command, cwd=dest, env=env, capture_output=True, text=True, timeout=180)
        assert result.returncode == 0, result.stdout + result.stderr
        folder, = dest.glob("m7350-backup-*")
        system = hashlib.sha256((folder / "mtd14.bin").read_bytes()).hexdigest()
        assert json.loads((folder / "stock-source.json").read_text()) == {
            "format": "m7350-raw-1", "unit": hashlib.sha256(SERIAL.encode()).hexdigest(), "system_sha256": system}
        assert len(list(folder.glob("mtd*.bin"))) == 13
        shutil.rmtree(dest)
    print("PASS: verified raw backups record matching local unit and system digests.")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--ssh"]:
        serve(*sys.argv[-2:])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("stock_zip", type=Path)
        parser.add_argument("--pwsh", default=os.environ.get("PWSH") or shutil.which("pwsh"))
        args = parser.parse_args()
        with tempfile.TemporaryDirectory() as tmp:
            test(Path(tmp), args.stock_zip, args.pwsh)
