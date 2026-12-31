# Start.vbs opens the window; the X button closes it by the page's own answer (not the 2.5 s fallback).
# ASCII only (Windows PowerShell 5.1).
param([Parameter(Mandatory = $true)][string]$Dir)
$ErrorActionPreference = 'Stop'
$Dir = (Resolve-Path $Dir).Path
& "$env:SystemRoot\System32\wscript.exe" (Join-Path $Dir 'Start.vbs')
$p = $null
for ($i = 0; $i -lt 120; $i++) {
    Start-Sleep -Milliseconds 500
    $p = Get-Process AinputCollect -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
    $s = Start-Process (Join-Path $Dir 'AinputCollect.exe') '--status' -Wait -PassThru -WindowStyle Hidden
    if ($p -and $s.ExitCode -eq 0) { break }
}
if (-not $p) { Write-Host 'FAILED: no window from Start.vbs'; exit 1 }
$listen = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.OwningProcess -eq $p.Id })
Write-Host ("window pid {0}, listening ports {1}" -f $p.Id, $listen.Count)
$t = [System.Diagnostics.Stopwatch]::StartNew()
[void]$p.CloseMainWindow()
if (-not $p.WaitForExit(15000)) { Write-Host 'FAILED: X did not close'; exit 1 }
$ms = $t.ElapsedMilliseconds
$mark = Get-ChildItem (Join-Path $env:LOCALAPPDATA 'AinputCollect\runtime') -Filter '*.json' | Where-Object { $_.Name -notin 'state.json' } | ForEach-Object { [System.IO.File]::ReadAllText($_.FullName) }
Write-Host ("closed in {0} ms" -f $ms)
Write-Host ($mark -join "`n")
if ($listen.Count -gt 0) { Write-Host 'FAILED: a port is open'; exit 1 }
if ($ms -gt 2400) { Write-Host 'FAILED: closed by the fallback, not by the page'; exit 1 }
Write-Host 'close probe: passed'
exit 0
