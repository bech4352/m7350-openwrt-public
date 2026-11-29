# SPDX-License-Identifier: GPL-2.0-only
# Inspect a saved v5.3 boot partition on the PC. No device connection needed.
param([Parameter(Position=0)][string]$BootDump = 'mtd6.bin')

$ErrorActionPreference = 'Stop'

function Get-PrefixHash([byte[]]$Bytes, [int]$Count) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        return [BitConverter]::ToString($sha.ComputeHash($Bytes, 0, $Count)).Replace('-', '').ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }
}

$file = Get-Item -LiteralPath $BootDump
if ($file.PSIsContainer -or $file.Length -ne 8257536) {
    throw 'Expected an 8,257,536-byte mtd6 partition dump from the v5.3.'
}
$boot = [IO.File]::ReadAllBytes($file.FullName)
$dumpHash = Get-PrefixHash $boot $boot.Length
Write-Output "mtd6 SHA-256 $dumpHash"
$manifest = Join-Path $file.DirectoryName 'SHA256SUMS'
if (Test-Path -LiteralPath $manifest -PathType Leaf) {
    $expected = @(foreach ($line in (Get-Content -LiteralPath $manifest)) {
        if ($line -match '^([0-9a-f]{64}) [ *](?:\./)?mtd6\.bin$') { $Matches[1] }
    })
    if ($expected.Count -eq 0) {
        Write-Output 'No mtd6.bin entry in the adjacent SHA256SUMS. Checking the stock and live readback hashes.'
    } elseif (@($expected | Where-Object { $_ -ne $dumpHash }).Count) {
        throw 'The mtd6.bin digest in SHA256SUMS differs from the saved file.'
    } else {
        Write-Output 'Full partition matches the saved SHA256SUMS entry.'
    }
}

$page = [BitConverter]::ToUInt32($boot, 36)
if ([Text.Encoding]::ASCII.GetString($boot, 0, 8) -ne 'ANDROID!' -or $page -ne 2048) {
    throw 'Missing Android boot header or unexpected NAND page size.'
}
$end = [long]$page
foreach ($field in @(8, 16, 24, 40)) {
    $length = [BitConverter]::ToUInt32($boot, $field)
    $end += [long]([Math]::Ceiling($length / [double]$page) * $page)
}
if ($end -gt $boot.Length) { throw 'Boot header sections extend past the dump.' }
$layoutHash = Get-PrefixHash $boot $end
Write-Output "Android header and padded sections ($end bytes) SHA-256 $layoutHash"

# The official EU 181220 package includes one extra, nonempty 2048-byte page
# after the kernel and QCDT. Compare the whole vendor file inside the dump.
$reference = '243ed82b5b16e77c2235f4c344250fa0786d987fc0e8776b703280700547d35b'
if ((Get-PrefixHash $boot 4524032) -ne $reference) {
    Write-Output 'The dump differs from the EU 181220 stock boot.img. Keep the full dump and identify its firmware build.'
    exit 2
}
Write-Output 'MATCH: the first 4,524,032 bytes equal the complete TP-Link EU v5 181220 boot.img.'
$liveHash = 'a2473004e9eb47aecb022a1a42cea17c49a74abff8c81eab303342699af97b25'
if ($dumpHash -ne $liveHash) {
    Write-Output 'The trailing partition bytes differ from the EU 181220 image with erased NAND padding. Compare with a readback of your own boot partition.'
    exit 2
}
Write-Output 'MATCH: the full 8,257,536-byte dump equals the verified EU 181220 boot image with erased NAND padding.'
