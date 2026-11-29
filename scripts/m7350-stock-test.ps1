# SPDX-License-Identifier: GPL-2.0-only
#requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true,Position=0)]
    [ValidateSet('Prepare','RestoreStock','Save','Stock','CheckStockBoot','OpenWrt','CheckOpenWrtBoot')]
    [string]$Step,
    [string]$RawDir,
    [string]$StorageBackup = 'm7350-storage-backup',
    [string]$TestDir = 'm7350-stock-test-data'
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'm7350-storage.ps1')

$base = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($TestDir)
$stockDir = Join-Path $base 'stock'
$currentDir = Join-Path $base 'openwrt'
$expandedBytes = 1148L * 126976
$bootBytes = 8257536
$stockFull = 'a2473004e9eb47aecb022a1a42cea17c49a74abff8c81eab303342699af97b25'
$currentFull = 'dc687711d899918bc40e54d5c7fd645cc6ab1b2703b3c8d9c69520555fac39cf'
$stockShort = '243ed82b5b16e77c2235f4c344250fa0786d987fc0e8776b703280700547d35b'
$currentShort = 'edb4553d157ffd24187e8b35586056f6e418addfb0e75d7be9e471ce696d9b2d'

function Digest([string]$File, [long]$Length) {
    if ((Get-Item -LiteralPath $File).Length -ne $Length) { throw "Incorrect file size for $File." }
    (Get-FileHash -Algorithm SHA256 -LiteralPath $File).Hash.ToLowerInvariant()
}
function CheckBoot([string]$Dir, [bool]$Stock) {
    $hash = $currentShort; $length = 7835648
    if ($Stock) { $hash = $stockShort; $length = 4524032 }
    if ((Digest (Join-Path $Dir 'boot.img') $length) -cne $hash) { throw "Boot image checksum mismatch in $Dir." }
}
function MakeBoot([string]$RawFile, [string]$Dir, [bool]$Stock) {
    $hash = $currentFull; $length = 7835648
    if ($Stock) { $hash = $stockFull; $length = 4524032 }
    if ((Digest $RawFile $bootBytes) -cne $hash) { throw "Unexpected full boot partition in $RawFile." }
    $reader = [IO.BinaryReader]::new([IO.File]::OpenRead($RawFile))
    try { $data = $reader.ReadBytes($length) } finally { $reader.Dispose() }
    [IO.File]::WriteAllBytes((Join-Path $Dir 'boot.img'), $data)
    CheckBoot $Dir $Stock
}
function ReadManifest([string]$Dir) {
    Get-Content -LiteralPath (Join-Path $Dir 'manifest.json') -Raw | ConvertFrom-Json
}
function WriteManifest([string]$Dir, $Value) {
    [IO.File]::WriteAllText((Join-Path $Dir 'manifest.json'), ($Value | ConvertTo-Json))
}
function SourceHash([string]$Dir, [string]$Name) {
    $pattern = '^([0-9a-fA-F]{64})\s+\*?' + [regex]::Escape($Name) + '$'
    $found = @(foreach ($line in Get-Content -LiteralPath (Join-Path $Dir 'SHA256SUMS')) {
        if ($line -match $pattern) { $Matches[1].ToLowerInvariant() }
    })
    if ($found.Count -ne 1) { throw "Expected one verified $Name entry in the original SHA256SUMS." }
    return $found[0]
}
function CheckSettingsPair([string]$Dir, [string]$RawHash, [string]$SettingsHash) {
    $path = Join-Path $Dir 'stock-source.json'
    if (Test-Path -LiteralPath $path) {
        $identity = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
        if ($identity.format -cne 'm7350-raw-1' -or $identity.unit -cne $owner.unit -or
            $identity.system_sha256 -cne $RawHash -or @($identity.PSObject.Properties).Count -ne 3) {
            throw 'The raw system backup and maintenance backup do not match.'
        }
    } elseif ($SettingsHash -cne $owner.hashes[1]) {
        throw 'Cannot pair these older backups. Keep both folders for inspection.'
    }
}
function StockFiles {
    $manifest = ReadManifest $stockDir
    if ($manifest.format -cne 'm7350-storage-1' -or $manifest.unit -cne $owner.unit -or
        $manifest.source_sha256 -cnotmatch '^[0-9a-f]{64}$' -or @($manifest.hashes).Count -ne 3) {
        throw 'Prepared stock manifest does not match the original unit.'
    }
    for ($i=0; $i -lt 3; $i++) {
        if ((FileDigest $stockDir $i) -cne $manifest.hashes[$i]) { throw "Prepared stock volume $i failed verification." }
    }
    CheckSettingsPair $stockDir $manifest.source_sha256 $manifest.hashes[1]
    CheckBoot $stockDir $true
    if (-not ('M7350StockUbi' -as [type])) { Add-Type -Path (Join-Path $PSScriptRoot 'M7350StockUbi.cs') }
    [M7350StockUbi]::CheckCleanCache((Join-Path $stockDir 'cachefs.vol'))
    return $manifest
}
function CurrentFiles {
    $manifest = ReadManifest $currentDir
    if ($manifest.format -cne 'm7350-expanded-1' -or $manifest.unit -cne $unit -or
        $manifest.hash -cnotmatch '^[0-9a-f]{64}$' -or
        (Digest (Join-Path $currentDir 'expanded.vol') $expandedBytes) -cne $manifest.hash -or
        (Digest (Join-Path $currentDir 'mtd6.bin') $bootBytes) -cne $currentFull) {
        throw 'The OpenWrt return snapshot is incomplete or belongs to a different unit.'
    }
    CheckBoot $currentDir $false
    return $manifest
}
function PeerHash([string]$Member) {
    $lines = @(Remote @('snapshot-hash',$unit,$Member))
    if ($lines.Count -ne 1 -or $lines[0] -cnotmatch '^[0-9a-f]{64}$') { throw "Invalid $Member readback." }
    return $lines[0]
}
function NewStage([string]$Dir) {
    $tmp = "$Dir.partial-$([Guid]::NewGuid().ToString('N'))"
    [void][IO.Directory]::CreateDirectory($tmp)
    return $tmp
}

$owner = ReadManifest $StorageBackup
if ($owner.format -cne 'm7350-storage-1' -or $owner.unit -cnotmatch '^[0-9a-f]{64}$' -or @($owner.hashes).Count -ne 3) {
    throw 'Expected the private three-volume backup made before reclaiming storage.'
}
if ($Step -in @('Prepare','RestoreStock','CheckStockBoot')) {
    for ($i=0; $i -lt 3; $i++) {
        if ((FileDigest $StorageBackup $i) -cne $owner.hashes[$i]) { throw "Original pre-reclaim backup volume $i failed verification." }
    }
}
if ($Step -eq 'Prepare') {
    if (-not $RawDir) {
        $folders = @(Get-ChildItem -Directory -Filter 'm7350-backup-*' | Where-Object {
            (Test-Path -LiteralPath (Join-Path $_.FullName 'mtd14.bin')) -and (Test-Path -LiteralPath (Join-Path $_.FullName 'mtd6.bin'))
        })
        if ($folders.Count -ne 1) { throw 'Select the original pre-install folder with -RawDir.' }
        $RawDir = $folders[0].FullName
    }
    $rawPath = (Get-Item -LiteralPath $RawDir).FullName
    $rawSystem = Join-Path $rawPath 'mtd14.bin'
    $sha = SourceHash $rawPath 'mtd14.bin'
    if ((SourceHash $rawPath 'mtd6.bin') -cne $stockFull) { throw 'The raw backup is not the verified EU 181220 boot layout.' }
    if (Test-Path -LiteralPath $stockDir) {
        $ready = StockFiles
        CheckSettingsPair $rawPath $sha $ready.hashes[1]
        if ($ready.source_sha256 -cne $sha -or (Digest $rawSystem 156237824) -cne $sha -or
            (Digest (Join-Path $rawPath 'mtd6.bin') $bootBytes) -cne $stockFull) { throw 'Prepared files refer to a different raw backup.' }
        Write-Host 'PASS: the verified clean stock set is already prepared.'
        return
    }
    $stage = NewStage $stockDir
    try {
        MakeBoot (Join-Path $rawPath 'mtd6.bin') $stage $true
        if (-not ('M7350StockUbi' -as [type])) { Add-Type -Path (Join-Path $PSScriptRoot 'M7350StockUbi.cs') }
        [M7350StockUbi]::Extract($rawSystem, $stage, $sha)
        $hashes = @(for ($i=0; $i -lt 3; $i++) { FileDigest $stage $i })
        CheckSettingsPair $rawPath $sha $hashes[1]
        $identityPath = Join-Path $rawPath 'stock-source.json'
        if (Test-Path -LiteralPath $identityPath) {
            [IO.File]::Copy($identityPath, (Join-Path $stage 'stock-source.json'))
        }
        WriteManifest $stage ([ordered]@{format='m7350-storage-1'; unit=$owner.unit; hashes=$hashes; source_sha256=$sha})
        [IO.Directory]::Move($stage, $stockDir)
    } finally {
        if ([IO.Directory]::Exists($stage)) { [IO.Directory]::Delete($stage, $true) }
    }
    Write-Host "PASS: clean stock boot, rootfs, usrfs and cachefs prepared on the PC from $sha."
    return
}

$status = @(Remote @('status'))
if ($status.Count -ne 1 -or $status[0] -cnotmatch '^M7350-STORAGE-1 ([0-9a-f]{64}) (original|expanded|partial)$') { throw 'Unexpected maintenance status.' }
$unit = $Matches[1]; $layout = $Matches[2]
if ($unit -cne $owner.unit) { throw 'This hotspot does not match the private backup.' }
$version = @(Remote @('stock-test-version'))
if ($version.Count -ne 1 -or $version[0] -cne 'M7350-STOCK-TEST-1') { throw 'Boot the RAM image included with the stock test.' }
Write-Host "USB maintenance is ready. System volume layout is $layout."
if ($Step -eq 'CheckStockBoot' -or $Step -eq 'CheckOpenWrtBoot') {
    $expected = $stockFull
    if ($Step -eq 'CheckOpenWrtBoot') { $expected = $currentFull }
    $readback = PeerHash 'boot'
    if ($readback -cne $expected) { throw "Boot readback mismatch: $readback. Keep maintenance running." }
    if ($Step -eq 'CheckStockBoot') {
        $factory = StockFiles
        for ($i=0; $i -lt 3; $i++) {
            $digest = @(Remote @('hash',$unit,"$i"))
            if ($digest.Count -ne 1 -or $digest[0] -cne $factory.hashes[$i]) { throw "Fresh readback differs for factory volume $i." }
        }
        Remote @('inspect-stock',$unit)
    } else {
        $snapshot = CurrentFiles
        if ((PeerHash 'expanded') -cne $snapshot.hash) { throw 'Fresh readback differs from the OpenWrt snapshot.' }
        Remote @('inspect-expanded',$unit)
    }
    Write-Host "PASS: $Step full mtd6 $readback"
    return
}
$factory = StockFiles
if ($Step -eq 'Save') {
    if ($layout -cne 'expanded') { throw 'Save requires the installed, expanded OpenWrt volume.' }
    Remote @('inspect-expanded',$unit)
    if (Test-Path -LiteralPath $currentDir) {
        $saved = CurrentFiles
        if ($saved.hash -cne (PeerHash 'expanded') -or $currentFull -cne (PeerHash 'boot')) { throw 'The existing return snapshot differs. Start a new test directory to save this state.' }
    } else {
        $stage = NewStage $currentDir
        Write-Host 'Saving the installed boot partition and the unmounted 139 MiB OpenWrt volume...'
        $boot = Join-Path $stage 'mtd6.bin'
        BinaryTransfer @('snapshot-read',$unit,'boot') $boot
        MakeBoot $boot $stage $false
        if ((PeerHash 'boot') -cne $currentFull) { throw 'Independent boot partition readback failed.' }
        $vol = Join-Path $stage 'expanded.vol'
        BinaryTransfer @('snapshot-read',$unit,'expanded') $vol
        $hash = Digest $vol $expandedBytes
        if ((PeerHash 'expanded') -cne $hash) { throw 'Independent expanded volume readback failed.' }
        WriteManifest $stage ([ordered]@{format='m7350-expanded-1'; unit=$unit; hash=$hash})
        [IO.Directory]::Move($stage, $currentDir)
    }
    Write-Host 'PASS: complete OpenWrt return snapshot and boot image verified.'
    return
}
if ($Step -ne 'RestoreStock') { $saved = CurrentFiles }
if ($Step -eq 'Stock' -or $Step -eq 'RestoreStock') {
    if ($Step -eq 'Stock' -and $layout -ceq 'expanded' -and
        ($saved.hash -cne (PeerHash 'expanded') -or $currentFull -cne (PeerHash 'boot'))) {
        throw 'The running installation has changed since the verified return snapshot.'
    }
    & (Join-Path $PSScriptRoot 'm7350-storage.ps1') Restore -BackupDir $stockDir
    Remote @('inspect-stock',$unit)
    Write-Host 'PASS: factory volumes restored from original raw backup; clean stock cache and filesystems checked.'
    return
}
if ($layout -ceq 'expanded') {
    if ((PeerHash 'expanded') -cne $saved.hash) { throw 'An expanded installation already exists and differs from this backup.' }
    Remote @('inspect-expanded',$unit)
} else {
    if ($layout -ceq 'original') { Remote @('inspect-stock',$unit) }
    BinaryTransfer @('return-expanded',$unit,$saved.hash) (Join-Path $currentDir 'expanded.vol') -Send
    if ((PeerHash 'expanded') -cne $saved.hash) { throw 'Published OpenWrt volume readback mismatch.' }
}
Write-Host 'PASS: the original expanded OpenWrt filesystem matches the PC return snapshot.'
