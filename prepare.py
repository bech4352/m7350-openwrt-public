#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Prepare the EU v5.3 install kit from checksum-pinned factory and OpenWrt downloads."""

import argparse
import gzip
import hashlib
import http.client
import io
import json
import lzma
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
from apk_extract import entries
from bootimg import parse_boot
from cpio_check import parse as parse_cpio
from maintenance import PACKAGES, maintenance_image
from mkbootimg import build
from persistent import make_installer, make_loader, root_files, root_tar
from ramdisk import build_initramfs

STOCK = "M7350_EU_V5_181220.zip"
ROOTFS = "openwrt-25.12.6-armsr-armv7-rootfs.tar.gz"
OPENWRT = "https://downloads.openwrt.org"
MIRROR = "https://mirror.accum.se/mirror/openwrt.org"
FEED = OPENWRT + "/releases/25.12.6"
BASE = FEED + "/packages/arm_cortex-a15_neon-vfpv4/base/"
TOOLS = FEED + "/packages/arm_cortex-a7_neon-vfpv4/packages/"
WIFI = {
    "wifi-scripts-1.0-r1.apk": "62ceec17f47cd3bb94082b270396112976e9e6d9bab61d3fc261ec5db25ef849",
    "wireless-tools-29-r6.apk": "f35422be9a2fb280d64d9f668571473900291994d5da657719f6006bd7f33f85",
    "ucode-mod-nl80211-2026.07.09~b885dd0f-r3.apk": "d58ab25f4519d09e35592270508ac2be2767286890adcbb30fc1c4b536752dae",
}
INPUTS = {
    STOCK: ("https://static.tp-link.com/2019/201901/20190122/M7350(EU)_V5_181220.zip",
            "de741b66b0a7350957186c5fd022a107675551951d1c50d77e62a3ab8749f491"),
    ROOTFS: (FEED + "/targets/armsr/armv7/" + ROOTFS,
             "f0e25d1b7abd6d317e416aed915820d85b8f1e2c457c1b2c38522e91c1e31aca"),
    **{name: (BASE + urllib.parse.quote(name), digest) for name, digest in WIFI.items()},
    **{name: (TOOLS + name, info[0]) for name, info in PACKAGES.items()},
}
COMPACT = "m7350-v5.3-lte-compact.img"
LOADER = "m7350-v5.3-openwrt-boot.img"
MAINTENANCE = "m7350-v5.3-storage-ram.img"
EXPECTED = {
    COMPACT: "80508083b980e169bb041fc78c14e4adb3fed74601a8c4430cb03e2c06094b28",
    LOADER: "edb4553d157ffd24187e8b35586056f6e418addfb0e75d7be9e471ce696d9b2d",
    MAINTENANCE: "872ccc014d671e92697062f7ee184a5c0fcffa825672c865667655997dd6ebce",
}
ROOT_TAR = "a7e8b85bfbd783166403ac454ed0da80ae6de71862a9e96b576b6cba9338a688"
HOST_TOOLS = ("backup-m7350.ps1", "check-stock-boot.ps1", "m7350-storage.ps1",
              "m7350-stock-test.ps1", "M7350StockUbi.cs", "m7350-install.py", "m7350_stock.py")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def get_input(cache, name, offline):
    path = cache / name
    url, checksum = INPUTS[name]
    if path.is_file():
        if digest(path.read_bytes()) != checksum:
            raise ValueError(f"Checksum mismatch for cached {name}. Move it aside and retry.")
        return path
    if offline:
        raise ValueError(f"Missing verified input {name} in {cache}.")
    sources = [url]
    if url.startswith(OPENWRT + "/"):
        sources.insert(0, MIRROR + url[len(OPENWRT):])
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        temp = Path(tmp) / name
        for source in sources:
            host = urllib.parse.urlsplit(source).hostname
            print(f"Downloading {name} from {host}", flush=True)
            try:
                with urllib.request.urlopen(source, timeout=60) as response, temp.open("wb") as f:
                    shutil.copyfileobj(response, f)
                break
            except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as exc:
                if source == sources[-1]:
                    raise OSError(f"Could not download {name} from {host}: {exc}") from exc
                print(f"{host} is unavailable. Trying the next source.", flush=True)
        if digest(temp.read_bytes()) != checksum:
            raise ValueError(f"Upstream checksum mismatch for {name}.")
        temp.replace(path)
    return path


def overlay_files(recipe, factory, inputs):
    files = {}
    for relative, mode in recipe["overlay"].items():
        if relative == "device/m7350-modem-test.sh":
            target = "usr/sbin/m7350-modem-test.sh"
        else:
            target = relative.split("/", 2)[2]
        files[target] = ("file", int(mode, 8), (ROOT / relative).read_bytes())

    wanted = set(recipe["wifi_files"])
    for package in WIFI:
        for kind, name, mode, data in entries(inputs[package].read_bytes()):
            if name in wanted and kind != "dir":
                files[name] = (kind, 0o755 if mode & 0o111 else 0o644, data)
                wanted.remove(name)
    if wanted:
        raise ValueError("Wi-Fi package files missing: " + ", ".join(sorted(wanted)))
    driver = factory.read("system/usr/lib/modules/3.18.20/extra/rtl8192es.ko")
    files["lib/modules/3.18.20/rtl8192es.ko"] = ("file", 0o644, driver)
    return files


def make_images(inputs):
    recipe = json.loads((ROOT / "scripts/image-inputs.json").read_text(encoding="utf-8"))
    with zipfile.ZipFile(inputs[STOCK]) as outer:
        update, = [n for n in outer.namelist() if n.endswith("_User.zip")]
        with zipfile.ZipFile(io.BytesIO(outer.read(update))) as factory:
            stock_boot = factory.read("boot.img")
            overlay = overlay_files(recipe, factory, inputs)
            runtime = {n: factory.read("system/" + n) for n in recipe["runtime_files"]}
            tools = {n: factory.read("system/" + n) for n in recipe["maintenance_files"]}

    print("Preparing and verifying the boot images...", flush=True)
    hdr, sections = parse_boot(stock_boot)
    raw = build_initramfs(inputs[ROOTFS], overlay)
    compressed = lzma.compress(raw, format=lzma.FORMAT_ALONE,
                               filters=[{"id": lzma.FILTER_LZMA1, "preset": 9, "dict_size": 1 << 20}])
    cmdline = " ".join(word for word in hdr["cmdline"].split() if word != "noinitrd")
    compact = build(sections["kernel"], ramdisk=compressed, dt=sections["dt.img"], cmdline=cmdline,
                    kernel_addr=hdr["kernel_addr"], ramdisk_addr=0x82000000, second_addr=hdr["second_addr"],
                    tags_addr=hdr["tags_addr"], page_size=hdr["page_size"])
    if digest(compact) != EXPECTED[COMPACT]:
        raise ValueError("Compact RAM image differs from the hardware-tested build.")
    hdr, parts = parse_boot(compact)
    owners = {}
    base, _ = parse_cpio(raw, owners=owners)
    loader = make_loader(hdr, parts, base, owners)
    packages = {name: inputs[name].read_bytes() for name in PACKAGES}
    maintenance = maintenance_image(hdr, parts, base, owners, tools, packages)
    images = {COMPACT: compact, LOADER: loader, MAINTENANCE: maintenance}
    for name, image in images.items():
        if digest(image) != EXPECTED[name]:
            raise ValueError(f"{name} differs from the hardware-tested build.")
    tar = root_tar(root_files(base, runtime), owners)
    if digest(tar) != ROOT_TAR:
        raise ValueError("Persistent root tar differs from the verified release.")
    # The OS byte of a gzip header varies between Python versions and platforms.
    # Check the tar itself, and bind the installer to the local gzip stream.
    archive = bytearray(gzip.compress(tar, compresslevel=9, mtime=0))
    archive[9] = 3
    images["m7350-openwrt-root.tar.gz"] = bytes(archive)
    images["m7350-stage-root.sh"] = make_installer(archive)
    return images


def prepare(args):
    cache = args.cache.resolve()
    target = args.output.resolve()
    if target.exists():
        raise ValueError(f"{target} already exists. Use the existing kit or select a new --output directory.")
    cache.mkdir(parents=True, exist_ok=True)
    inputs = {name: get_input(cache, name, args.offline) for name in INPUTS}
    files = make_images(inputs)
    files["START-HERE.md"] = (ROOT / "docs/install-v5.3.md").read_bytes()
    files["BACK-TO-STOCK.md"] = (ROOT / "docs/back-to-stock-v5.3.md").read_bytes()
    for name in HOST_TOOLS:
        files[name] = (ROOT / "scripts" / name).read_bytes()
    files["SHA256SUMS"] = "".join(f"{digest(data)}  {name}\n" for name, data in files.items()).encode("ascii")
    target.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "kit"
        stage.mkdir()
        for name, data in files.items():
            (stage / name).write_bytes(data)
        stage.rename(target)
    print(f"Ready: {target}\nOpen START-HERE.md in that folder.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("work/inputs"), help="directory for verified downloads")
    parser.add_argument("--offline", action="store_true", help="use only inputs already in the cache")
    parser.add_argument("--output", type=Path, default=Path("install"), help="write the install kit to a new directory")
    try:
        prepare(parser.parse_args())
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        sys.exit(str(exc))
