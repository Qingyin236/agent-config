#requires -Version 7.0
[CmdletBinding()]
param([switch]$Restore, [switch]$DryRun, [switch]$Check, [string]$Profile)

$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'On Ubuntu, run ./install.sh instead.' }
$params = @('-B', (Join-Path $PSScriptRoot 'scripts\install.py'))
if ($Restore) { $params += '--restore' }
if ($DryRun) { $params += '--dry-run' }
if ($Check) { $params += '--check' }
if ($Profile) { $params += @('--profile', $Profile) }
if (Get-Command py.exe -ErrorAction SilentlyContinue) {
    & py.exe -3 @params
} else {
    & python.exe @params
}
exit $LASTEXITCODE
