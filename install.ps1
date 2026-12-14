#requires -Version 7.0
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'On Ubuntu, run ./install.sh instead.' }
$root = $PSScriptRoot
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fffffff'
$backup = Join-Path $HOME ".agent-config-backups\$stamp"
$plugins = Join-Path $root 'opencode\plugins'

function Move-ForBackup([IO.FileSystemInfo]$Item, [string]$To) {
    $from = $Item.FullName
    try {
        $Item.MoveTo($To)
        return
    } catch {
        # Windows can block renaming a parent of a watched plugin directory.
        # Move its children individually, without following any reparse points.
        if ($_.Exception.GetBaseException().HResult -ne 0x80070005 -or
            $Item -isnot [IO.DirectoryInfo] -or
            ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            (Test-Path -LiteralPath $To)) { throw }
    }
    $children = $Item.GetFileSystemInfos()
    if (!$children.Count) { throw "Cannot move directory: $from" }
    [void][IO.Directory]::CreateDirectory($To)
    $done = [Collections.Generic.Stack[string]]::new()
    try {
        foreach ($child in $children) {
            $name = $child.Name
            Move-ForBackup $child (Join-Path $To $name)
            $done.Push($name)
        }
        [IO.Directory]::Delete($from) # empty only
    } catch {
        while ($done.Count) {
            $name = $done.Pop()
            Move-ForBackup (Get-Item -Force -LiteralPath (Join-Path $To $name)) (Join-Path $from $name)
        }
        [IO.Directory]::Delete($To)
        throw
    }
}

function Install-Link([string]$Source, [string]$RelativePath, [string]$Kind) {
    $dest = Join-Path $HOME $RelativePath
    $parent = Split-Path -Parent $dest
    [void][IO.Directory]::CreateDirectory($parent)
    $old = Get-Item -Force -LiteralPath $dest -ErrorAction SilentlyContinue
    if ($old -and $old.LinkType -eq $Kind -and $old.Target -eq $Source) {
        Write-Host "Already linked: $dest"
        return
    }

    # Prepare the replacement before moving anything. Never recurse into a link.
    $temp = Join-Path $parent ('.agent-config-' + [guid]::NewGuid())
    $saved = Join-Path $backup $RelativePath
    $moved = $false
    try {
        try {
            $next = New-Item -ItemType $Kind -Path $temp -Target $Source
        } catch {
            if ($Kind -ne 'SymbolicLink') { throw }
            Write-Warning "File symlink unavailable; using a copy for $dest. Re-run after updates."
            if ($old -and !$old.LinkType -and !$old.PSIsContainer -and
                (Get-FileHash -LiteralPath $dest).Hash -eq (Get-FileHash -LiteralPath $Source).Hash) {
                return
            }
            $next = Copy-Item -LiteralPath $Source -Destination $temp -PassThru
        }
        if ($old) {
            [void][IO.Directory]::CreateDirectory((Split-Path -Parent $saved))
            Move-ForBackup $old $saved
            $moved = $true
            Write-Host "Backup: $saved"
        }
        $next.MoveTo($dest)
        Write-Host "Installed: $dest"
    } catch {
        if ($moved) { Move-ForBackup (Get-Item -Force -LiteralPath $saved) $dest }
        throw
    } finally {
        if ([IO.Directory]::Exists($temp)) { [IO.Directory]::Delete($temp) }
        elseif ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
    }
}

foreach ($rel in 'skills', 'opencode\plugins', 'opencode\opencode.jsonc', 'opencode\cli.json') {
    if (!(Test-Path -LiteralPath (Join-Path $root $rel))) { throw "Missing: $rel" }
}
$bun = (Get-Command bun.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (!$bun) {
    $bun = @("$HOME\.bun\bin\bun.exe", "$HOME\.cherrystudio\bin\bun.exe") |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
}
if (!$bun) { throw 'Install Bun and put bun.exe on PATH first.' }

# Fail before switching the live configuration if dependencies are unavailable.
foreach ($dir in Get-ChildItem -LiteralPath $plugins -Directory) {
    if ($dir.Name -eq 'node_modules' -or !(Test-Path -LiteralPath (Join-Path $dir.FullName 'package.json'))) { continue }
    Push-Location -LiteralPath $dir.FullName
    try {
        Write-Host "bun install: $($dir.Name)"
        & $bun install
        if ($LASTEXITCODE -ne 0) { throw "bun install failed: $($dir.Name)" }
    } finally { Pop-Location }
}

Install-Link "$root\skills" '.config\opencode\skills' Junction
Install-Link "$root\skills" '.gemini\config\skills' Junction
Install-Link $plugins '.config\opencode\plugins' Junction
foreach ($file in 'opencode.jsonc', 'cli.json') {
    Install-Link "$root\opencode\$file" ".config\opencode\$file" SymbolicLink
}
