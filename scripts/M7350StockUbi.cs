// SPDX-License-Identifier: GPL-2.0-only
// Offline decoder for the M7350(EU) v5.3 factory mtd14 partition backup.
// On-flash formats and duplicate selection follow Linux drivers/mtd/ubi.
using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;

public static class M7350StockUbi
{
    const int Peb = 131072, Vid = 2048, Data = 4096, Leb = Peb - Data;
    const uint Layout = 0x7fffefff;
    static readonly int[] Blocks = { 438, 90, 620, 2 };
    static readonly string[] Names = { "rootfs", "usrfs", "cachefs" };

    static void Require(bool condition, string reason)
    {
        if (!condition) throw new InvalidDataException(reason);
    }

    static uint Be(byte[] data, int n)
    {
        return ((uint)data[n] << 24) | ((uint)data[n+1] << 16) | ((uint)data[n+2] << 8) | data[n+3];
    }

    static uint Le(byte[] data, int n)
    {
        return (uint)data[n] | ((uint)data[n+1] << 8) | ((uint)data[n+2] << 16) | ((uint)data[n+3] << 24);
    }

    // Kernel crc32_le(0xffffffff, ...), without the usual final inversion.
    static uint Crc(byte[] data, int start, int length)
    {
        uint crc = 0xffffffff;
        for (int i = start; i < start + length; i++) {
            crc ^= data[i];
            for (int bit = 0; bit < 8; bit++)
                crc = (crc & 1) != 0 ? (crc >> 1) ^ 0xedb88320U : crc >> 1;
        }
        return crc;
    }

    static bool Erased(byte[] raw, int start, int count)
    {
        for (int i = start; i < start + count; i++) if (raw[i] != 0xff) return false;
        return true;
    }

    static ulong Sequence(byte[] raw, int peb)
    {
        int v = peb * Peb + Vid;
        return ((ulong)Be(raw, v + 40) << 32) | Be(raw, v + 44);
    }

    // Of two VIDs for a logical block choose the newer sequence number,
    // unless its wear-leveling copy is incomplete (ubi_compare_lebs).
    static int Select(byte[] raw, int a, int b)
    {
        ulong sa = Sequence(raw, a), sb = Sequence(raw, b);
        Require(sa != sb, "Duplicate logical block has ambiguous sequence numbers.");
        int newer = sa > sb ? a : b;
        int v = newer * Peb + Vid;
        if (raw[v+6] != 0) {
            uint size = Be(raw, v+20);
            Require(size <= Leb, "Invalid wear-leveling copy size.");
            if (Crc(raw, newer*Peb+Data, (int)size) != Be(raw, v+32)) return newer == a ? b : a;
        }
        return newer;
    }

    static void CheckTable(byte[] raw, int start)
    {
        const int record = 172;
        for (int id = 0; id < 128; id++) {
            int o = start + id*record;
            Require(Be(raw, o+168) == Crc(raw, o, 168), "Invalid UBI volume table CRC.");
            if (id >= Names.Length) {
                Require(Be(raw, o) == 0, "An extra user volume is present.");
                continue;
            }
            int length = (raw[o+14] << 8) | raw[o+15];
            Require(length == Names[id].Length && Encoding.ASCII.GetString(raw, o+16, length) == Names[id]
                    && Be(raw, o) == Blocks[id] && Be(raw, o+4) == 1 && Be(raw, o+8) == 0
                    && raw[o+12] == 1 && raw[o+13] == 0, "Unexpected or incomplete factory volume " + id);
        }
    }

    static void CheckSuperblock(byte[] raw, int start, int blocks)
    {
        Require(Le(raw, start) == 0x06101831 && Le(raw, start+16) == 4096 && raw[start+20] == 6
                && Le(raw, start+4) == Crc(raw, start+8, 4096-8), "Invalid UBIFS superblock.");
        uint count = Le(raw, start+40);
        Require(Le(raw, start+32) == 2048 && Le(raw, start+36) == Leb
                && count > 0 && count <= blocks && Le(raw, start+44) >= count, "Unexpected UBIFS geometry.");
    }

    public static void CheckCleanCache(string path)
    {
        // An uncompressed UBIFS root-directory entry for a staging tree identifies
        // a post-install cache even if its volume name and geometry still look stock.
        const string root = "m7350-openwrt", staging = ".m7350-openwrt-staging";
        byte[] buf = File.ReadAllBytes(path);
        for (int n = 0; n + 56 < buf.Length; n += 8) {
            if (buf[n] != 0x31 || buf[n+20] != 2 || Le(buf, n) != 0x06101831 || Le(buf, n+24) != 1) continue;
            int length = buf[n+50] | (buf[n+51] << 8);
            if (length != root.Length && length != staging.Length) continue;
            int size = 56 + length + 1;
            if (n + size > buf.Length || Le(buf, n+16) != size || buf[n+size-1] != 0) continue;
            string name = Encoding.ASCII.GetString(buf, n+56, length);
            if ((name == root || name == staging) && Le(buf, n+4) == Crc(buf, n+8, size-8))
                throw new InvalidDataException("Cache contains OpenWrt staging history. Select the original pre-install raw backup.");
        }
    }

    public static void Extract(string path, string directory, string expectedSha256)
    {
        Require(new FileInfo(path).Length == 1192L*Peb, "Expected a data-only 149 MiB mtd14.bin.");
        byte[] raw = File.ReadAllBytes(path);
        using (var sha = SHA256.Create()) {
            string actual = BitConverter.ToString(sha.ComputeHash(raw)).Replace("-", "");
            Require(String.Equals(expectedSha256, actual, StringComparison.OrdinalIgnoreCase), "Raw system dump SHA-256 mismatch.");
        }
        var map = new int[4][];
        for (int id = 0; id < map.Length; id++) {
            map[id] = new int[Blocks[id]];
            for (int j = 0; j < Blocks[id]; j++) map[id][j] = -1;
        }
        uint image = 0;
        for (int peb = 0; peb < 1192; peb++) {
            int p = peb*Peb, v = p+Vid;
            if (Erased(raw, p, 64)) {
                Require(Erased(raw, p, Peb), "Nonempty PEB with erased EC header at " + peb);
                continue;
            }
            Require(Be(raw, p) == 0x55424923 && raw[p+4] == 1 && Be(raw, p+60) == Crc(raw,p,60)
                    && Be(raw,p+16) == Vid && Be(raw,p+20) == Data, "Bad EC header at PEB " + peb);
            uint seq = Be(raw, p+24);
            if (seq != 0) {
                Require(image == 0 || image == seq, "Mixed UBI images in dump.");
                image = seq;
            }
            if (Erased(raw, v, 64)) continue;
            Require(Be(raw, v) == 0x55424921 && raw[v+4] == 1 && Be(raw,v+60) == Crc(raw,v,60),
                    "Bad VID header at PEB " + peb);
            uint number = Be(raw,v+8), lnum = Be(raw,v+12);
            // The EU 181220 kernel has CONFIG_MTD_UBI_FASTMAP disabled.
            Require(number < 3 || number == Layout, "Unknown volume ID " + number);
            int id = number == Layout ? 3 : (int)number;
            Require(raw[v+5] == 1 && raw[v+6] <= 1 && Be(raw,v+28) == 0 && lnum < Blocks[id],
                    "Unexpected VID fields at PEB " + peb);
            int previous = map[id][lnum];
            map[id][lnum] = previous < 0 ? peb : Select(raw, previous, peb);
        }
        // A healthy, offline factory snapshot has two agreeing table copies.
        Require(map[3][0] >= 0 && map[3][1] >= 0, "Missing redundant UBI layout table.");
        for (int i=0; i<2; i++) CheckTable(raw, map[3][i]*Peb+Data);
        int a = map[3][0]*Peb+Data, b = map[3][1]*Peb+Data;
        for (int i=0; i<128*172; i++) Require(raw[a+i] == raw[b+i], "UBI layout copies disagree.");
        byte[] empty = new byte[Leb];
        for (int i = 0; i < empty.Length; i++) empty[i] = 0xff;
        for (int id = 0; id < Names.Length; id++) {
            Require(map[id][0] >= 0, "Missing superblock for " + Names[id]);
            CheckSuperblock(raw, map[id][0]*Peb+Data, Blocks[id]);
            using (var output = new FileStream(Path.Combine(directory, Names[id]+".vol"), FileMode.CreateNew, FileAccess.Write, FileShare.None)) {
                foreach (int p in map[id]) {
                    if (p < 0) output.Write(empty, 0, Leb);
                    else output.Write(raw, p*Peb+Data, Leb);
                }
            }
        }
        CheckCleanCache(Path.Combine(directory, "cachefs.vol"));
    }
}
