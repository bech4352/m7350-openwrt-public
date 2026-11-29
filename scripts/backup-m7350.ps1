# SPDX-License-Identifier: GPL-2.0-only
# Run from Downloads while the M7350(EU) v5.3 is RAM-booted and reachable by USB SSH.
#requires -Version 5.1
$ErrorActionPreference = 'Stop'

$ssh = (Get-Command ssh -CommandType Application | Select-Object -First 1).Source
$sshOptions = @('-T', '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=15',
                '-o', 'ServerAliveCountMax=3', 'root@192.168.1.1')
$names = @('sbl', 'mibib', 'efs2', 'tz', 'rpm', 'aboot', 'boot', 'scrub',
           'modem', 'misc', 'recovery', 'fota', 'recoveryfs', 'sec', 'system')
# Number of 128 KiB erase blocks per partition in the v5.3 layout.
$blocks = @(10, 10, 96, 6, 3, 5, 63, 95, 290, 81, 62, 12, 121, 2, 1192)
$readable = @(0) + @(3..14)

function Get-BackupUnit {
    $line = (& $ssh @sshOptions cat /proc/cmdline) -join ' '
    if ($LASTEXITCODE -ne 0) { throw 'Could not read the boot command line over USB.' }
    $values = [regex]::Matches($line, '(?:^|\s)androidboot\.serialno=([^\s]+)')
    if ($values.Count) {
        $serial = $values[$values.Count - 1].Groups[1].Value
    } else {
        $serial = (& $ssh @sshOptions cat /sys/devices/soc0/serial_number) -join ''
        if ($LASTEXITCODE -ne 0 -or -not $serial) { throw 'Could not identify the connected hotspot.' }
    }
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        return [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::ASCII.GetBytes($serial))).Replace('-', '').ToLowerInvariant()
    } finally { $sha.Dispose() }
}

function Receive-Mtd([int]$Index, [string]$Path) {
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo.FileName = $ssh
    $process.StartInfo.Arguments = ($sshOptions + @('cat', "/dev/mtd$Index")) -join ' '
    $process.StartInfo.UseShellExecute = $false
    $process.StartInfo.RedirectStandardOutput = $true
    $started = $false
    try {
        $file = [IO.File]::Open($Path, 'CreateNew', 'Write', 'None')
        try {
            $started = $process.Start()
            # Windows PowerShell 5.1 converts native stdout to text in a pipeline.
            # Keep the SSH payload as bytes all the way to the file on the PC.
            $process.StandardOutput.BaseStream.CopyTo($file)
            $process.WaitForExit()
            if ($process.ExitCode -ne 0) { throw "SSH read exited with code $($process.ExitCode)." }
        } finally {
            $file.Dispose()
        }
    } finally {
        try {
            if ($started -and -not $process.HasExited) { $process.Kill() }
        } finally {
            $process.Dispose()
        }
    }
}

$map = @(& $ssh @sshOptions cat /proc/mtd)
if ($LASTEXITCODE -ne 0) { throw 'Could not read /proc/mtd over USB SSH.' }
if ($map.Count -ne $names.Count + 1 -or $map[0] -notmatch '^dev:\s+size\s+erasesize\s+name\s*$') {
    throw 'Unexpected partition map. Expected the 15 entries from the M7350(EU) v5.3.'
}
for ($i = 0; $i -lt $names.Count; $i++) {
    $expected = 'mtd{0}: {1:x8} 00020000 "{2}"' -f $i, ($blocks[$i] * 131072), $names[$i]
    $row = $map[$i + 1].Trim() -replace '\s+', ' '
    if ($row -cne $expected) {
        throw "Unexpected partition map at mtd$i. Stopping before reading any partition."
    }
}

$unit = Get-BackupUnit
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$suffix = [Guid]::NewGuid().ToString('N').Substring(0, 8)
$folder = (New-Item -ItemType Directory -Name "m7350-backup-$stamp-$suffix").FullName
$manifest = Join-Path $folder 'SHA256SUMS'
$coverage = Join-Path $folder 'coverage.txt'
[IO.File]::WriteAllLines((Join-Path $folder 'proc-mtd.txt'), [string[]]$map)
[IO.File]::WriteAllText($manifest, '')
$omitted = 'Skipped mtd1 (mibib) and mtd2 (efs2). Raw reads hang in the v5 NAND driver.'
[IO.File]::WriteAllText($coverage, "$omitted`nSHA256SUMS lists verified partition data files (without NAND OOB).`n")
Write-Host "Saving to $folder"
Write-Host $omitted

$verified = 0
foreach ($i in $readable) {
    $name = $names[$i]
    $bytes = $blocks[$i] * 131072
    $filename = "mtd$i.bin"
    $final = Join-Path $folder $filename
    $partial = "$final.partial"
    Write-Host "Reading mtd$i ($name, $bytes bytes)..."
    try {
        Receive-Mtd $i $partial
        $length = (Get-Item -LiteralPath $partial).Length
        if ($length -ne $bytes) { throw "Received $length bytes, expected $bytes." }
        Write-Host "Checking $filename against the hotspot..."
        $source = @(& $ssh @sshOptions sha256sum "/dev/mtd$i")
        if ($LASTEXITCODE -ne 0 -or $source.Count -ne 1 -or
            $source[0] -notmatch "^([0-9a-f]{64})\s+\*?/dev/mtd$i$") {
            throw 'Could not obtain the source SHA-256.'
        }
        $digest = $Matches[1].ToLowerInvariant()
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $partial).Hash -ne $digest) {
            throw 'The saved file differs from the second read of the live partition.'
        }
    } catch {
        $failure = "Failed mtd$i ($name). $($_.Exception.Message)"
        Write-Warning $failure
        [IO.File]::AppendAllText($coverage, "$failure`n")
        continue
    }
    [IO.File]::Move($partial, $final)
    if ($i -eq 14) { $systemHash = $digest }
    [IO.File]::AppendAllText($manifest, "$digest  $filename`n")
    Write-Host "Verified $filename ($name) $digest"
    $verified++
}
$summary = "$verified/15 raw partitions verified ($verified/13 readable)."
[IO.File]::AppendAllText($coverage, "$summary`n")
if ($verified -ne $readable.Count) { throw "$summary Details in $coverage" }
if ((Get-BackupUnit) -cne $unit) { throw 'The connected hotspot changed during backup.' }
$identity = [ordered]@{ format='m7350-raw-1'; unit=$unit; system_sha256=$systemHash }
[IO.File]::WriteAllText((Join-Path $folder 'stock-source.json'), ($identity | ConvertTo-Json))
Write-Host "$summary Saved to $folder"
