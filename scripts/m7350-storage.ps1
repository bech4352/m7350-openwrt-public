# SPDX-License-Identifier: GPL-2.0-only
#requires -Version 5.1
[CmdletBinding()]
param(
    [ValidateSet('Status','Backup','Reclaim','Restore')][string]$Action = 'Status',
    [string]$BackupDir = 'm7350-storage-backup'
)
$ErrorActionPreference = 'Stop'
$ssh = (Get-Command ssh -CommandType Application | Select-Object -First 1).Source
$options = @('-T','-o','ConnectTimeout=10','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3',
             '-o','HostKeyAlias=m7350-storage-ram','-o','StrictHostKeyChecking=accept-new','-o','BatchMode=yes',
             'root@192.168.3.1','m7350-storage')
$names = @('rootfs.vol','usrfs.vol','cachefs.vol')
$lengths = @(438,90,620) | ForEach-Object { [long]$_ * 126976 }
$dest = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BackupDir)

function Remote([string[]]$Words) {
    & $ssh @options @Words
    if ($LASTEXITCODE -ne 0) { throw "Maintenance command $($Words[0]) failed ($LASTEXITCODE)." }
}
function BinaryTransfer([string[]]$Words, [string]$Path, [switch]$Send) {
    # Only fixed commands, decimal ids and validated hex hashes go on the SSH
    # command line. File paths stay local. PowerShell 5.1 text pipes corrupt NAND data.
    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo.FileName = $ssh
    $proc.StartInfo.Arguments = ($options + $Words) -join ' '
    $proc.StartInfo.UseShellExecute = $false
    $proc.StartInfo.RedirectStandardInput = [bool]$Send
    $proc.StartInfo.RedirectStandardOutput = -not $Send
    $started = $false
    try {
        if ($Send) { $file = [IO.File]::OpenRead($Path) }
        else { $file = [IO.File]::Open($Path, 'CreateNew', 'Write', 'None') }
        try {
            $started = $proc.Start()
            if ($Send) {
                $file.CopyTo($proc.StandardInput.BaseStream)
                $proc.StandardInput.BaseStream.Close()
            } else {
                $proc.StandardOutput.BaseStream.CopyTo($file)
            }
            $proc.WaitForExit()
            if ($proc.ExitCode -ne 0) { throw "SSH transfer of $Path failed ($($proc.ExitCode))." }
        } finally { $file.Dispose() }
    } finally {
        try { if ($started -and -not $proc.HasExited) { $proc.Kill() } } finally { $proc.Dispose() }
    }
}
function FileDigest([string]$Dir, [int]$Index) {
    $path = Join-Path $Dir $names[$Index]
    if ((Get-Item -LiteralPath $path).Length -ne $lengths[$Index]) { throw "Incorrect backup size for $path." }
    (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLowerInvariant()
}
# The stock test uses the same byte-preserving SSH transport and USB options.
if ($MyInvocation.InvocationName -eq '.') { return }
$status = @(Remote @('status'))
if ($status.Count -ne 1 -or $status[0] -cnotmatch '^M7350-STORAGE-1 ([0-9a-f]{64}) (original|partial|expanded)$') {
    throw 'Unexpected response from the maintenance image.'
}
$unit = $Matches[1]
$layout = $Matches[2]
Write-Host "USB maintenance is ready. System volume layout is $layout."
if ($Action -eq 'Status') { return }

if ($Action -eq 'Backup') {
    if ($layout -ne 'original') { throw 'The original three volumes are required for a new backup.' }
    if (Test-Path -LiteralPath $dest) { throw "Backup directory already exists. Use the existing backup or choose a new -BackupDir." }
    $temp = "$dest.partial-$([Guid]::NewGuid().ToString('N'))"
    [void][IO.Directory]::CreateDirectory($temp)
    $hashes = @()
    for ($i = 0; $i -lt 3; $i++) {
        Write-Host "Saving and verifying $($names[$i]) ($($lengths[$i]) bytes)..."
        BinaryTransfer @('read',$unit,"$i") (Join-Path $temp $names[$i])
        $hash = FileDigest $temp $i
        $peer = @(Remote @('hash',$unit,"$i"))
        if ($peer.Count -ne 1 -or $peer[0] -cne $hash) { throw "Independent device readback failed for $($names[$i])." }
        $hashes += $hash
        Write-Host "Verified $($names[$i]) $hash"
    }
    $manifest = [ordered]@{ format = 'm7350-storage-1'; unit = $unit; hashes = $hashes }
    [IO.File]::WriteAllText((Join-Path $temp 'manifest.json'), ($manifest | ConvertTo-Json))
    [IO.Directory]::Move($temp, $dest)
    Write-Host "PASS: three logical volume backups verified in $dest"
    return
}

$manifest = Get-Content -LiteralPath (Join-Path $dest 'manifest.json') -Raw | ConvertFrom-Json
if ($manifest.format -cne 'm7350-storage-1' -or $manifest.unit -cne $unit -or @($manifest.hashes).Count -ne 3) {
    throw 'Backup manifest does not match this unit.'
}
$hashes = @($manifest.hashes)
for ($i = 0; $i -lt 3; $i++) {
    if ($hashes[$i] -cnotmatch '^[0-9a-f]{64}$' -or (FileDigest $dest $i) -cne $hashes[$i]) {
        throw "Backup checksum mismatch for $($names[$i])."
    }
}
if ($Action -eq 'Reclaim') {
    Remote (@('reclaim',$unit) + $hashes)
} else {
    $result = @(Remote (@('restore-begin',$unit) + $hashes))
    $result | ForEach-Object { Write-Host $_ }
    if ($result -contains 'ALREADY-RESTORED') { return }
    for ($i = 0; $i -lt 3; $i++) {
        if ($result -notcontains "WRITE $i") { continue }
        Write-Host "Restoring $($names[$i])..."
        BinaryTransfer @('restore-write',$unit,"$i",$hashes[$i]) (Join-Path $dest $names[$i]) -Send
    }
    Remote (@('restore-finish',$unit) + $hashes)
}
