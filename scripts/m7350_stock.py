# SPDX-License-Identifier: GPL-2.0-only
"""Decode a pre-install M7350(EU) v5.3 raw system backup into its three UBI volumes."""

import hashlib
import mmap
import struct
import zlib

PEB = 131072
VID = 2048
DATA = 4096
LEB = PEB - DATA
PEBS = 1192
LAYOUT = 0x7fffefff
ERASED = b"\xff" * PEB
EMPTY_LEB = ERASED[:LEB]
TABLE_SIZE = 128 * 172


def require(valid, reason):
    if not valid:
        raise ValueError(reason)


def crc(data):
    # UBI and UBIFS use the kernel CRC32 with no final inversion.
    return zlib.crc32(data) ^ 0xffffffff


def u32(buf, offset):
    return struct.unpack_from(">I", buf, offset)[0]


def choose_block(raw, first, second):
    """Apply Linux UBI's sequence and interrupted wear-leveling-copy rules."""
    a = struct.unpack_from(">Q", raw, first + VID + 40)[0]
    b = struct.unpack_from(">Q", raw, second + VID + 40)[0]
    require(a != b, "Ambiguous sequence numbers for duplicate UBI blocks.")
    newer, older = (first, second) if a > b else (second, first)
    v = newer + VID
    if raw[v + 6]:
        size = u32(raw, v + 20)
        require(size <= LEB, "Invalid wear-leveling copy size.")
        if crc(raw[newer + DATA:newer + DATA + size]) != u32(raw, v + 32):
            return older
    return newer


def block_map(raw, volumes):
    blocks = {i: [None] * (size // LEB) for i, (_, size) in enumerate(volumes)}
    blocks[LAYOUT] = [None, None]
    image_seq = 0
    for p in range(0, len(raw), PEB):
        ec = raw[p:p + 64]
        if ec == ERASED[:64]:
            require(raw[p:p + PEB] == ERASED, "Nonempty block with erased UBI header.")
            continue
        require(ec[:5] == b"UBI#\x01" and crc(ec[:60]) == u32(ec, 60)
                and struct.unpack_from(">II", ec, 16) == (VID, DATA), "Bad EC header.")
        seq = u32(ec, 24)
        if seq:
            require(image_seq in (0, seq), "Mixed UBI images in system backup.")
            image_seq = seq
        vid = raw[p + VID:p + VID + 64]
        if vid == ERASED[:64]:
            continue
        require(vid[:5] == b"UBI!\x01" and crc(vid[:60]) == u32(vid, 60), "Bad VID header.")
        volume, lnum = struct.unpack_from(">II", vid, 8)
        require(volume in blocks and lnum < len(blocks[volume]) and vid[5] == 1
                and vid[6] <= 1 and u32(vid, 28) == 0, "Unexpected UBI volume or logical block.")
        old = blocks[volume][lnum]
        blocks[volume][lnum] = p if old is None else choose_block(raw, old, p)
    return blocks


def check_layout(raw, blocks, volumes):
    require(None not in blocks[LAYOUT], "Missing redundant UBI volume table.")
    a, b = (p + DATA for p in blocks[LAYOUT])
    table = raw[a:a + TABLE_SIZE]
    require(table == raw[b:b + TABLE_SIZE], "UBI volume tables disagree.")
    for i in range(128):
        record = table[172 * i:172 * (i + 1)]
        require(crc(record[:168]) == u32(record, 168), "Invalid UBI volume table CRC.")
        if i >= len(volumes):
            require(u32(record, 0) == 0, "Unexpected extra UBI volume.")
            continue
        name = volumes[i][0][:-4].encode("ascii")
        fields = struct.unpack_from(">IIIBBH", record)
        require(fields == (len(blocks[i]), 1, 0, 1, 0, len(name)) and record[16:16 + len(name)] == name,
                "Unexpected or incomplete factory volume.")
        require(blocks[i][0] is not None, "Missing UBIFS superblock.")
        start = blocks[i][0] + DATA
        sb = raw[start:start + 4096]
        magic, checksum = struct.unpack_from("<II", sb)
        minimum, leb, count, maximum = struct.unpack_from("<IIII", sb, 32)
        require(magic == 0x06101831 and checksum == crc(sb[8:]) and sb[20] == 6
                and struct.unpack_from("<I", sb, 16)[0] == len(sb), "Invalid UBIFS superblock.")
        require((minimum, leb) == (2048, LEB) and 0 < count <= len(blocks[i]) and maximum >= count,
                "Unexpected UBIFS geometry.")


def check_clean_cache(path):
    # Directory entry names are stored uncompressed. Even an older valid entry
    # for either staging directory means this cache was captured after installation began.
    with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        for name in (b"m7350-openwrt", b".m7350-openwrt-staging"):
            needle = name + b"\0"
            pos = data.find(needle)
            while pos >= 0:
                start = pos - 56  # offsetof(struct ubifs_dent_node, name)
                if (start >= 0 and start % 8 == 0 and data[start:start + 4] == b"\x31\x18\x10\x06"
                        and data[start + 20] == 2 and struct.unpack_from("<I", data, start + 24)[0] == 1
                        and struct.unpack_from("<I", data, start + 16)[0] == 56 + len(needle)
                        and struct.unpack_from("<H", data, start + 50)[0] == len(name)
                        and struct.unpack_from("<I", data, start + 4)[0] == crc(data[start + 8:pos + len(needle)])):
                    raise ValueError("Cache contains OpenWrt staging history. Select the original pre-install raw backup.")
                pos = data.find(needle, pos + len(needle))


def extract(path, directory, expected_sha, volumes):
    """Validate the raw backup and write factory logical bytes in Linux UBI read order."""
    require(path.stat().st_size == PEBS * PEB, "Expected a 156,237,824-byte mtd14.bin.")
    with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as raw:
        require(len(raw) == PEBS * PEB and hashlib.sha256(raw).hexdigest() == expected_sha,
                "Raw system backup SHA-256 mismatch.")
        blocks = block_map(raw, volumes)
        check_layout(raw, blocks, volumes)
        for i, (name, _) in enumerate(volumes):
            with (directory / name).open("xb") as out:
                for p in blocks[i]:
                    out.write(EMPTY_LEB if p is None else raw[p + DATA:p + PEB])
    check_clean_cache(directory / "cachefs.vol")
