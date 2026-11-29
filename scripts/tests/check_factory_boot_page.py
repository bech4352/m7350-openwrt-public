#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the final page of the EU 181220 factory boot image offline."""
import argparse
import io
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import prepare
from bootimg import pad, parse_boot


def check(cache):
    package = prepare.get_input(cache, prepare.STOCK, offline=True)
    with zipfile.ZipFile(package) as outer:
        update, = [name for name in outer.namelist() if name.endswith("_User.zip")]
        with zipfile.ZipFile(io.BytesIO(outer.read(update))) as factory:
            image = factory.read("boot.img")

    header, _ = parse_boot(image)
    page = header["page_size"]
    sections = ("kernel_size", "ramdisk_size", "second_size", "dt_size")
    end = page + sum(pad(header[name], page) for name in sections)
    tail = image[end:]
    if (page, end, len(tail)) != (2048, 4521984, 2048):
        raise ValueError("Unexpected factory boot image layout")
    if not all(tail[:256]) or tail[256:] != bytes(1792):
        raise ValueError("Unexpected final-page contents")
    print(f"Header and aligned sections: {end:,} bytes")
    print("Extra page: 256 nonzero bytes followed by 1,792 zero bytes")
    print(f"Complete factory boot image: {len(image):,} bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("work/inputs"),
                        help="input cache created by prepare.py")
    try:
        check(parser.parse_args().cache)
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        sys.exit(str(exc))
