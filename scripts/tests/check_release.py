#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Inspect prepared boot images and the persistent root before a public release."""
import argparse
import hashlib
import lzma
import re
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import prepare
from bootimg import parse_boot
from cpio_check import parse as parse_cpio

PRIVATE_PATH = re.compile(r"(^|/)(?:\.ssh|\.aws|\.gnupg|\.git|known_hosts(?:\.old)?|authorized_keys|"
                         r"id_(?:rsa|ecdsa|ed25519)|dropbear_[^/]+_host_key|ssh_host_[^/]+_key|"
                         r"uhttpd\.(?:key|crt)|random\.seed|urandom\.seed|machine-id|"
                         r"stock-source\.json|m7350-persistence-test|[^/]*\.vol|mtd[0-9]+\.bin)(?:/|$)")
PRIVATE_PEM = re.compile(rb"^-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----\r?$", re.M)


def check_tree(label, files, upstream_shadow, deny):
    for name, blob in files.items():
        if PRIVATE_PATH.search(name) or PRIVATE_PEM.search(blob):
            raise ValueError(f"{label} contains an unexpected credential or unit file at {name}")
        if any(needle in blob.lower() or needle in name.lower().encode() for needle in deny):
            raise ValueError(f"{label} contains a private audit value at {name}")
    if files.get("etc/shadow") != upstream_shadow:
        raise ValueError(f"{label} password database differs from the official OpenWrt input")
    if "etc/config/wireless" in files:
        raise ValueError(f"{label} contains a provisioned wireless profile")
    print(f"Verified {label} ({len(files)} entries).")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", type=Path, default=Path("install"))
    parser.add_argument("--cache", type=Path, default=Path("work/inputs"))
    parser.add_argument("--deny-file", type=Path, help="optional local file of private values, one per line")
    args = parser.parse_args()
    deny = [] if args.deny_file is None else [v.lower() for v in args.deny_file.read_bytes().splitlines() if v]
    rootfs = args.cache / prepare.ROOTFS
    if hashlib.sha256(rootfs.read_bytes()).hexdigest() != prepare.INPUTS[prepare.ROOTFS][1]:
        raise ValueError("OpenWrt reference rootfs checksum mismatch")
    with tarfile.open(rootfs) as archive:
        shadow, = [m for m in archive if m.name.removeprefix("./") == "etc/shadow"]
        upstream_shadow = archive.extractfile(shadow).read()
    for name, expected in prepare.EXPECTED.items():
        image = (args.kit / name).read_bytes()
        if hashlib.sha256(image).hexdigest() != expected:
            raise ValueError(f"Unexpected firmware digest for {name}")
        header, sections = parse_boot(image)
        if re.search(r"(?:serialno|macaddr|imsi|imei)=", header["cmdline"], re.I):
            raise ValueError(f"{name} embeds a unit identifier in its boot command line")
        entries, _ = parse_cpio(lzma.decompress(sections["ramdisk"]))
        check_tree(name, {k: v[1] for k, v in entries.items()}, upstream_shadow, deny)
    with tarfile.open(args.kit / "m7350-openwrt-root.tar.gz") as archive:
        files = {m.name: archive.extractfile(m).read() if m.isfile() else m.linkname.encode() for m in archive}
        check_tree("persistent root", files, upstream_shadow, deny)


if __name__ == "__main__":
    main()
